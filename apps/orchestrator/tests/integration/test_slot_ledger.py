"""The slot ledger on the webhook path (ADR-020 step 5)."""

import asyncio
import hashlib
import hmac
import json
import logging
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from google.api_core.exceptions import Forbidden

from runnerforge import handlers
from runnerforge.admission import ALLOWLISTED, Admission
from runnerforge.compute_client import MAX_VM_RUN_DURATION, OperationHandle
from runnerforge.job_store import CreateResult
from runnerforge.main import app
from runnerforge.models import WorkflowJobEvent
from runnerforge.registry import BETA_DEFAULTS
from runnerforge.slots import (
    EXPIRY_SLACK,
    NO_CAPS,
    Caps,
    FirestoreSlotLedger,
    Holder,
)

SECRET = b"test-secret"
client = TestClient(app)
failing_client = TestClient(app, raise_server_exceptions=False)
# queued_job_payload.json: run 26389905440, job 77678867086, attempt 3.
KEY = "26389905440-77678867086-3"
VM_NAME = f"runnerforge-{KEY}"
INSTALLATION_ID = 135399152
LIMITED = Admission(admitted=True, reason="approved", limits=BETA_DEFAULTS, record=True)
UNLIMITED = Admission(admitted=True, reason="approved", record=True)
CAPS = Caps(max_total_vms=1, max_total_vcpus=16)


def _headers(body: bytes) -> dict[str, str]:
    signature = "sha256=" + hmac.new(SECRET, body, hashlib.sha256).hexdigest()
    return {"X-Hub-Signature-256": signature, "X-GitHub-Event": "workflow_job"}


def _payload(fixtures_dir, action: str = "queued", **job_fields) -> bytes:
    payload = json.loads((fixtures_dir / "queued_job_payload.json").read_text())
    payload["action"] = action
    payload["workflow_job"].update(job_fields)
    return json.dumps(payload).encode()


def _mock_tokens(status: int = 200) -> None:
    respx.post(
        f"https://api.github.com/app/installations/{INSTALLATION_ID}/access_tokens"
    ).mock(
        return_value=httpx.Response(
            status,
            json={
                "token": "ghs_installation",
                "expires_at": "2026-05-30T11:00:00Z",
                "permissions": {
                    "actions": "read",
                    "metadata": "read",
                    "administration": "write",
                },
                "repository_selection": "selected",
            },
        )
    )
    respx.post(
        "https://api.github.com/repos/rumankazi/runnerforge/actions/runners/registration-token"
    ).mock(
        return_value=httpx.Response(
            200, json={"token": "ghs_reg", "expires_at": "2026-05-30T11:00:00Z"}
        )
    )


def _handle() -> OperationHandle:
    return OperationHandle(
        name="op-1",
        project="test-project",
        zone="europe-west4-a",
        spot=False,
        machine_type="n2-standard-2",
        image_version="0.2.0",
    )


@pytest.fixture
def created(monkeypatch) -> AsyncMock:
    create = AsyncMock(return_value=_handle())
    monkeypatch.setattr("runnerforge.handlers.create_vm", create)
    monkeypatch.setattr("runnerforge.main.wait_for_vm_creation", AsyncMock())
    return create


def _event(fixtures_dir, **job_fields) -> WorkflowJobEvent:
    return WorkflowJobEvent.model_validate_json(_payload(fixtures_dir, **job_fields))


def _outcomes(caplog) -> list[tuple[str, str | None]]:
    return [
        (r.outcome, getattr(r, "reason", None))
        for r in caplog.records
        if r.message == "Queued webhook outcome"
    ]


@pytest.fixture
def ledger(monkeypatch, db):
    """The real ledger, on in-memory Firestore transactions."""
    monkeypatch.setattr("runnerforge.slots._ledger", FirestoreSlotLedger(db))
    return db


def _holder(name: str, iid: int = 8) -> dict:
    now = datetime.now(UTC)
    later = now + timedelta(hours=1)
    return Holder(name, iid, None, 4, "webhook", now, later).to_value()


# --- queued ---


@respx.mock
def test_queued_takes_a_slot_before_the_insert(
    fixtures_dir, fake_job_store, fake_slot_ledger, created
):
    _mock_tokens()
    body = _payload(fixtures_dir, labels=["runnerforge", "small"])

    response = client.post("/webhook", content=body, headers=_headers(body))

    assert response.status_code == 200
    [(req, caps)] = fake_slot_ledger.acquired
    assert (req.vm_name, req.installation_id, req.job_key) == (
        VM_NAME,
        INSTALLATION_ID,
        KEY,
    )
    # n2-standard-2, sized from its name while the cache is empty.
    assert (req.vcpus, req.per_installation, req.source) == (2, None, "webhook")
    expected = datetime.now(UTC) + MAX_VM_RUN_DURATION + EXPIRY_SLACK
    assert abs((req.expires_at - expected).total_seconds()) < 5
    assert caps == NO_CAPS
    created.assert_awaited_once()
    assert fake_slot_ledger.released == []


@respx.mock
async def test_three_queued_at_once_under_a_limit_of_two(
    fixtures_dir, fake_job_store, ledger, created, caplog
):
    _mock_tokens()
    jobs = [101, 102, 103]

    with caplog.at_level(logging.INFO):
        await asyncio.gather(
            *(
                handlers.handle_queued(
                    _event(fixtures_dir, id=job), received_at=0.0, admission=LIMITED
                )
                for job in jobs
            )
        )

    assert BETA_DEFAULTS.max_concurrent_vms == 2
    assert sorted(_outcomes(caplog), key=str) == [
        ("deferred", "limit_concurrency"),
        ("vm_submitted", None),
        ("vm_submitted", None),
    ]
    assert created.await_count == len(ledger.docs["pool"]["holders"]) == 2
    # The one without a slot is the one with a deferral.
    [(key, rec)] = ledger.jobs.items()
    assert f"runnerforge-{key}" not in ledger.docs["pool"]["holders"]
    assert rec["decision"]["reason"] == "limit_concurrency"


# --- queued: the ledger can't answer ---


@respx.mock
@pytest.mark.parametrize("existing", [False, True])
async def test_owner_caps_off_ledger_down_still_gets_a_vm(
    fixtures_dir, fake_job_store, ledger, created, caplog, existing
):
    ledger.fail = RuntimeError("down")
    if existing:
        created.return_value = None
    _mock_tokens()

    with caplog.at_level(logging.INFO):
        await handlers.handle_queued(
            _event(fixtures_dir), received_at=0.0, admission=ALLOWLISTED
        )

    created.assert_awaited_once()
    kind = "already_exists" if existing else "vm_submitted"
    assert _outcomes(caplog) == [(kind, "slot_unrecorded")]
    decision = fake_job_store.fact("decision")["fact"]
    assert (decision["kind"], decision["slot_unrecorded"]) == (kind, True)


@respx.mock
async def test_owner_caps_on_ledger_down_is_deferred(
    fixtures_dir, monkeypatch, fake_job_store, ledger, created, caplog
):
    """The caps protect the pool's quota from everyone, the owner included."""
    monkeypatch.setattr(handlers, "CAPS", CAPS)
    ledger.fail = RuntimeError("down")

    with caplog.at_level(logging.INFO):
        await handlers.handle_queued(_event(fixtures_dir), received_at=0.0)

    created.assert_not_awaited()
    assert _outcomes(caplog) == [("deferred", "slots_unavailable")]
    assert fake_job_store.fact("decision")["fact"] == {
        "kind": "deferred",
        "reason": "slots_unavailable",
        "machine_type": "n2-standard-4",
        "spot": False,
    }


@respx.mock
async def test_owner_caps_on_pool_full_is_deferred(
    fixtures_dir, monkeypatch, fake_job_store, ledger, created, caplog
):
    monkeypatch.setattr(handlers, "CAPS", CAPS)
    ledger.docs["pool"] = {"holders": {"a": _holder("a")}}
    event = _event(fixtures_dir)

    with caplog.at_level(logging.INFO):
        await handlers.handle_queued(event, received_at=0.0)

    created.assert_not_awaited()
    assert _outcomes(caplog) == [("deferred", "pool_full")]
    [deferred] = [r for r in caplog.records if r.message == "Job deferred"]
    assert deferred.reason == "pool_full" and not hasattr(deferred, "active_vms")
    assert ledger.jobs[KEY]["decision"]["reason"] == "pool_full"
    waiter = ledger.docs["pool"]["waiters"][KEY]
    assert waiter["queued_at"] == event.workflow_job.created_at
    # Written with the decision, not again on its own.
    assert fake_job_store.names() == []


@respx.mock
@pytest.mark.parametrize("caps", [NO_CAPS, CAPS])
async def test_approved_unlimited_ledger_down_is_deferred(
    fixtures_dir, monkeypatch, fake_job_store, ledger, created, caplog, caps
):
    """Unlimited like the owner, but not the owner."""
    monkeypatch.setattr(handlers, "CAPS", caps)
    ledger.fail = RuntimeError("down")

    with caplog.at_level(logging.INFO):
        await handlers.handle_queued(
            _event(fixtures_dir), received_at=0.0, admission=UNLIMITED
        )

    created.assert_not_awaited()
    assert _outcomes(caplog) == [("deferred", "slots_unavailable")]


@respx.mock
async def test_tenant_store_unknown_goes_straight_to_the_transaction(
    fixtures_dir, fake_job_store, ledger, created, caplog
):
    fake_job_store.create_result = CreateResult.UNKNOWN
    ledger.docs["inst-135399152"] = {"holders": {n: _holder(n) for n in ("a", "b")}}

    with caplog.at_level(logging.INFO):
        await handlers.handle_queued(
            _event(fixtures_dir), received_at=0.0, admission=LIMITED
        )

    created.assert_not_awaited()
    assert _outcomes(caplog) == [("deferred", "limit_concurrency")]
    # The transaction made the record the store's own create didn't.
    assert ledger.jobs[KEY]["installation_id"] == INSTALLATION_ID
    [deferred] = [r for r in caplog.records if r.message == "Job deferred"]
    assert (deferred.reason, deferred.active_vms) == ("limit_concurrency", 2)


@respx.mock
async def test_a_fallback_deferral_is_tried_even_after_the_store_failed(
    fixtures_dir, fake_job_store, ledger, created, caplog
):
    fake_job_store.create_result = CreateResult.UNKNOWN
    ledger.fail = RuntimeError("down")

    with caplog.at_level(logging.INFO):
        await handlers.handle_queued(
            _event(fixtures_dir), received_at=0.0, admission=LIMITED
        )

    assert _outcomes(caplog) == [("deferred", "slots_unavailable")]
    assert fake_job_store.fact("decision")["fact"]["reason"] == "slots_unavailable"


@respx.mock
@pytest.mark.parametrize(
    ("result", "outcome"),
    [
        # The reconciler starts it from the record the create made.
        (CreateResult.CREATED, "deferred"),
        (CreateResult.EXISTS_OPEN, "rejected"),
        (CreateResult.UNKNOWN, "rejected"),
    ],
)
async def test_a_deferral_no_write_recorded_is_rejected(
    fixtures_dir, fake_job_store, ledger, created, caplog, result, outcome
):
    ledger.fail = RuntimeError("down")
    fake_job_store.create_result = result
    fake_job_store.record_result = False

    with caplog.at_level(logging.INFO):
        handle = await handlers.handle_queued(
            _event(fixtures_dir), received_at=0.0, admission=LIMITED
        )

    assert handle is None
    created.assert_not_awaited()
    assert _outcomes(caplog) == [(outcome, "slots_unavailable")]
    warnings = [
        r.levelno
        for r in caplog.records
        if r.message == "Deferral not recorded, rejecting"
    ]
    assert warnings == ([logging.WARNING] if outcome == "rejected" else [])


@respx.mock
@pytest.mark.parametrize(
    ("admission", "caps", "waits"),
    [
        (LIMITED, NO_CAPS, True),
        (UNLIMITED, NO_CAPS, True),
        (ALLOWLISTED, CAPS, True),
        (ALLOWLISTED, NO_CAPS, False),
        (Admission(admitted=False, reason="suspended", record=True), NO_CAPS, False),
    ],
    ids=["limited", "unlimited", "owner-capped", "owner", "not-admitted"],
)
async def test_a_job_that_needs_a_slot_is_deferred_from_its_first_write(
    fixtures_dir, monkeypatch, fake_job_store, fake_slot_ledger, created, admission,
    caps, waits,
):  # fmt: skip
    monkeypatch.setattr(handlers, "CAPS", caps)
    _mock_tokens()

    await handlers.handle_queued(
        _event(fixtures_dir), received_at=0.0, admission=admission
    )

    [(_, record)] = fake_job_store.created
    assert ("decision" in record) is waits
    if waits:
        first = record["decision"]
        assert (first["kind"], first["reason"], first["source"]) == (
            "deferred",
            "slots_unavailable",
            "webhook",
        )
        assert datetime.now(UTC) - first["at"] < timedelta(seconds=5)
        # Facts merge into the record: nothing of the first one may stay.
        final = fake_job_store.fact("decision")
        assert (final["fact"]["kind"], final["fact"]["reason"]) == (
            "vm_submitted",
            None,
        )
        assert "decision" not in final["base"]


@respx.mock
async def test_a_disabled_ledger_fails_closed_for_a_tenant(
    fixtures_dir, fake_job_store, created, caplog
):
    with caplog.at_level(logging.INFO):
        await handlers.handle_queued(
            _event(fixtures_dir), received_at=0.0, admission=LIMITED
        )

    created.assert_not_awaited()
    assert _outcomes(caplog) == [("deferred", "slots_unavailable")]


@respx.mock
async def test_moved_on_makes_no_vm(
    fixtures_dir, monkeypatch, fake_job_store, ledger, created, caplog
):
    """A redelivery of a job the reconciler already started."""
    monkeypatch.setattr(handlers, "CAPS", CAPS)
    ledger.docs["pool"] = {"holders": {"a": _holder("a")}}
    ledger.jobs[KEY] = {"open": True, "decision": {"kind": "vm_submitted", "start": 1}}

    with caplog.at_level(logging.INFO):
        await handlers.handle_queued(_event(fixtures_dir), received_at=0.0)

    created.assert_not_awaited()
    assert _outcomes(caplog) == [("already_completed", "moved_on")]
    assert ledger.jobs[KEY]["decision"] == {"kind": "vm_submitted", "start": 1}


@respx.mock
async def test_a_job_bigger_than_the_vcpu_cap_is_rejected(
    fixtures_dir, monkeypatch, fake_job_store, ledger, created, caplog
):
    monkeypatch.setattr(handlers, "CAPS", Caps(max_total_vcpus=2))

    with caplog.at_level(logging.INFO):
        await handlers.handle_queued(_event(fixtures_dir), received_at=0.0)

    created.assert_not_awaited()
    assert _outcomes(caplog) == [("rejected", "limit_size")]
    [rejected] = [r for r in caplog.records if r.message == "Limit rejected"]
    assert rejected.max_size is None
    assert ledger.transactions == []


@respx.mock
@pytest.mark.parametrize(
    ("spent", "timeout"), [(0.0, 3.0), (1.5, 3.0), (3.0, 2.0), (4.5, 1.0), (9.0, 1.0)]
)
async def test_slot_timeout_shrinks_with_firestore_time_spent(
    fixtures_dir, fake_job_store, fake_slot_ledger, created, spent, timeout
):
    _mock_tokens()

    await handlers.handle_queued(
        _event(fixtures_dir),
        received_at=0.0,
        admission=LIMITED,
        firestore_seconds=spent,
    )

    assert fake_slot_ledger.timeouts == [pytest.approx(timeout, abs=0.1)]


@respx.mock
async def test_slot_timeout_counts_the_record_create(
    fixtures_dir, monkeypatch, fake_job_store, fake_slot_ledger, created
):
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(handlers, "time", SimpleNamespace(monotonic=lambda: clock.now))
    create = fake_job_store.create_if_absent

    async def slow_create(key, base):
        clock.now += 1.25
        return await create(key, base)

    monkeypatch.setattr(fake_job_store, "create_if_absent", slow_create)
    _mock_tokens()

    await handlers.handle_queued(
        _event(fixtures_dir), received_at=0.0, admission=LIMITED, firestore_seconds=2.0
    )

    assert fake_slot_ledger.timeouts == [pytest.approx(5.0 - 2.0 - 1.25)]


@respx.mock
async def test_redelivery_of_a_held_job_is_not_deferred(
    fixtures_dir, fake_job_store, ledger, created, caplog
):
    """Its own VM exists, and with another one the tenant is at its limit."""
    held = {n: _holder(n, INSTALLATION_ID) for n in (VM_NAME, "other")}
    ledger.docs[f"inst-{INSTALLATION_ID}"] = {"holders": held}
    ledger.docs["pool"] = {"holders": held}
    created.return_value = None  # GCE: AlreadyExists
    _mock_tokens()

    with caplog.at_level(logging.INFO):
        await handlers.handle_queued(
            _event(fixtures_dir), received_at=0.0, admission=LIMITED
        )

    assert _outcomes(caplog) == [("already_exists", None)]


@respx.mock
def test_owner_caps_off_store_down_skips_the_ledger(
    fixtures_dir, fake_job_store, fake_slot_ledger, created, caplog
):
    fake_job_store.create_result = CreateResult.UNKNOWN
    _mock_tokens()
    body = _payload(fixtures_dir)

    with caplog.at_level(logging.INFO):
        response = client.post("/webhook", content=body, headers=_headers(body))

    assert response.status_code == 200
    assert fake_slot_ledger.acquired == []
    created.assert_awaited_once()
    [record] = [r for r in caplog.records if r.message == "Slot decision"]
    assert (record.outcome, record.reason, record.vm_name) == (
        "skipped",
        "store_unavailable",
        VM_NAME,
    )
    assert _outcomes(caplog) == [("vm_submitted", "slot_unrecorded")]


@respx.mock
@pytest.mark.parametrize(("outcome", "released"), [("granted", True), ("held", False)])
def test_a_token_failure_releases_only_a_slot_this_call_took(
    fixtures_dir, fake_job_store, fake_slot_ledger, outcome, released
):
    """A `held` slot belongs to an earlier delivery of the same job, whose VM
    may exist: releasing it would free a slot still in use."""
    fake_slot_ledger.outcome = outcome
    _mock_tokens(status=500)
    body = _payload(fixtures_dir)

    response = failing_client.post("/webhook", content=body, headers=_headers(body))

    assert response.status_code == 500
    expected = [(VM_NAME, INSTALLATION_ID, True)] if released else []
    assert fake_slot_ledger.released == expected


@respx.mock
def test_an_insert_failure_keeps_the_slot(
    fixtures_dir, monkeypatch, fake_job_store, fake_slot_ledger
):
    """GCE may have made the VM anyway; repair drops the slot if it didn't."""
    _mock_tokens()
    monkeypatch.setattr(
        "runnerforge.handlers.create_vm",
        AsyncMock(side_effect=Forbidden("QUOTA_EXCEEDED")),
    )
    body = _payload(fixtures_dir)

    response = failing_client.post("/webhook", content=body, headers=_headers(body))

    assert response.status_code == 500
    assert fake_job_store.fact("errored")["fact"]["stage"] == "gce_insert"
    assert fake_slot_ledger.released == []


@respx.mock
async def test_a_limited_tenant_asks_for_its_limit(
    fixtures_dir, fake_job_store, fake_slot_ledger, created
):
    _mock_tokens()

    await handlers.handle_queued(
        _event(fixtures_dir), received_at=0.0, admission=LIMITED
    )

    [(req, _)] = fake_slot_ledger.acquired
    assert req.per_installation == BETA_DEFAULTS.max_concurrent_vms
    runtime = timedelta(minutes=BETA_DEFAULTS.max_runtime_minutes)
    assert req.expires_at - datetime.now(UTC) > runtime


@respx.mock
def test_queued_without_a_ledger_logs_no_slot_decision(
    fixtures_dir, fake_job_store, created, caplog
):
    """JOB_STORE=none: no ledger, and no line on every job about it."""
    fake_job_store.create_result = CreateResult.UNKNOWN
    _mock_tokens()
    body = _payload(fixtures_dir)

    with caplog.at_level(logging.INFO):
        response = client.post("/webhook", content=body, headers=_headers(body))

    assert response.status_code == 200
    created.assert_awaited_once()
    assert not [r for r in caplog.records if r.message == "Slot decision"]
    assert _outcomes(caplog) == [("vm_submitted", None)]


# --- completed ---


def _completed(fixtures_dir, runner_name: str = "runnerforge-1-2-1") -> bytes:
    return _payload(
        fixtures_dir, "completed", conclusion="success", runner_name=runner_name
    )


def test_completed_releases_the_vm_it_deletes(
    fixtures_dir, monkeypatch, fake_slot_ledger
):
    monkeypatch.setattr(
        "runnerforge.handlers.get_vm_labels_by_job", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        "runnerforge.handlers.get_vm_labels_by_name",
        AsyncMock(
            return_value={
                "runner": "runnerforge",
                "installation_id": str(INSTALLATION_ID),
            }
        ),
    )
    delete = AsyncMock(return_value="op-delete")
    monkeypatch.setattr("runnerforge.handlers.delete_vm", delete)
    body = _completed(fixtures_dir)

    response = client.post("/webhook", content=body, headers=_headers(body))

    assert response.status_code == 200
    delete.assert_awaited_once()
    # Its labels were checked: owned.
    assert fake_slot_ledger.released == [("runnerforge-1-2-1", INSTALLATION_ID, True)]


def test_completed_releases_a_vm_already_gone(
    fixtures_dir, monkeypatch, fake_slot_ledger
):
    """A preempted Spot VM: GCE deleted it before the webhook came."""
    monkeypatch.setattr(
        "runnerforge.handlers.get_vm_labels_by_job", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        "runnerforge.handlers.get_vm_labels_by_name", AsyncMock(return_value=None)
    )
    body = _completed(fixtures_dir)

    response = client.post("/webhook", content=body, headers=_headers(body))

    assert response.status_code == 200
    # Nothing proves the name was ours: only a slot it holds is released.
    assert fake_slot_ledger.released == [("runnerforge-1-2-1", INSTALLATION_ID, False)]


def test_completed_from_an_installation_without_records_releases_nothing(
    fixtures_dir, monkeypatch, fake_slot_ledger
):
    """It can't hold a slot, and anyone can send a `completed` naming a
    runner that doesn't exist."""
    monkeypatch.setattr("runnerforge.main.ALLOWED_INSTALLATION_IDS", {1})
    monkeypatch.setattr(
        "runnerforge.handlers.get_vm_labels_by_job", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        "runnerforge.handlers.get_vm_labels_by_name", AsyncMock(return_value=None)
    )
    body = _completed(fixtures_dir, "runnerforge-made-up")

    response = client.post("/webhook", content=body, headers=_headers(body))

    assert response.status_code == 200
    assert fake_slot_ledger.released == []


@pytest.mark.parametrize(
    "labels",
    [
        {"runner": "runnerforge", "installation_id": "999"},
        {"runner": "other", "installation_id": str(INSTALLATION_ID)},
    ],
)
def test_completed_releases_nothing_for_a_vm_it_wont_delete(
    fixtures_dir, monkeypatch, fake_slot_ledger, labels
):
    monkeypatch.setattr(
        "runnerforge.handlers.get_vm_labels_by_job", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        "runnerforge.handlers.get_vm_labels_by_name", AsyncMock(return_value=labels)
    )
    monkeypatch.setattr("runnerforge.handlers.delete_vm", AsyncMock())
    body = _completed(fixtures_dir)

    response = client.post("/webhook", content=body, headers=_headers(body))

    assert response.status_code == 200
    assert fake_slot_ledger.released == []
