import asyncio
import copy
import logging
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from google.api_core.exceptions import (
    AlreadyExists,
    NotFound,
    ServiceUnavailable,
)
from google.auth.exceptions import DefaultCredentialsError

from runnerforge import job_store
from runnerforge.config import parse_job_store
from runnerforge.job_store import (
    Claim,
    CreateResult,
    FirestoreJobStore,
    NoopJobStore,
    base_fields,
    job_key,
)
from runnerforge.models import WorkflowJobEvent
from runnerforge.slots import NO_CAPS, Caps, Holder, SlotRequest

KEY = "111-222-1"
BASE = {"installation_id": 7, "schema_version": 1}


def _event(created_at: datetime | None) -> WorkflowJobEvent:
    return WorkflowJobEvent.model_validate(
        {
            "action": "queued",
            "workflow_job": {
                "id": 222,
                "workflow_name": "ci",
                "labels": ["runnerforge", "small"],
                "run_id": 111,
                "run_attempt": 1,
                "created_at": created_at,
            },
            "repository": {
                "id": 9,
                "full_name": "octo/repo",
                "owner": {"id": 1, "login": "octo", "type": "User"},
            },
            "installation": {"id": 7},
            "sender": {"id": 1, "login": "octo", "type": "User"},
        }
    )


def _client_with_doc(doc: MagicMock) -> MagicMock:
    # collection() and document() are sync; only the document methods await.
    client = MagicMock()
    client.collection.return_value.document.return_value = doc
    return client


def _failure_records(caplog) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.message == "Job store write failed"]


# --- config ---


@pytest.mark.parametrize(
    ("value", "expected"),
    [("none", "none"), ("firestore", "firestore"), (" Firestore ", "firestore")],
)
def test_parse_job_store_accepts_known_values(value, expected):
    assert parse_job_store(value) == expected


def test_parse_job_store_rejects_unknown_value():
    with pytest.raises(ValueError, match="JOB_STORE must be"):
        parse_job_store("firestor")


# --- key and base fields ---


def test_job_key_matches_vm_name_suffix():
    assert job_key(run_id=111, job_id=222, run_attempt=1) == "111-222-1"


def test_base_fields_use_github_created_at():
    created = datetime(2026, 10, 30, 8, 0, tzinfo=UTC)

    base = base_fields(_event(created), received_at=0.0)

    assert base == {
        "installation_id": 7,
        "repository_id": 9,
        "repo": "octo/repo",
        "run_id": 111,
        "job_id": 222,
        "run_attempt": 1,
        "labels": ["runnerforge", "small"],
        "queued_at": created,
        "expire_at": created + timedelta(days=90),
        "next_check_at": created + timedelta(minutes=5),
        "schema_version": 1,
    }


def test_base_fields_fall_back_to_received_at_without_created_at():
    received = datetime(2026, 10, 30, 9, 0, tzinfo=UTC)

    base = base_fields(_event(None), received_at=received.timestamp())

    assert base["queued_at"] == received
    assert base["queued_at"].tzinfo is not None
    assert base["expire_at"] == received + timedelta(days=90)


# --- no-op store ---


async def test_noop_store_reports_unknown_and_writes_nothing():
    store = NoopJobStore()

    assert await store.create_if_absent(KEY, BASE) is CreateResult.UNKNOWN
    assert await store.record_fact(KEY, BASE, "decision", {"kind": "x"}) is False


# --- Firestore store: create_if_absent ---


async def test_create_if_absent_creates_open_record():
    doc = MagicMock()
    doc.create = AsyncMock()
    client = _client_with_doc(doc)

    result = await FirestoreJobStore(client).create_if_absent(KEY, BASE)

    assert result is CreateResult.CREATED
    client.collection.assert_called_once_with("jobs")
    client.collection.return_value.document.assert_called_once_with(KEY)
    doc.create.assert_awaited_once_with({**BASE, "open": True}, retry=job_store._RETRY)


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        ({"open": True}, CreateResult.EXISTS_OPEN),
        ({"open": False}, CreateResult.EXISTS_CLOSED),
        ({}, CreateResult.EXISTS_OPEN),
        (None, CreateResult.EXISTS_OPEN),
    ],
)
async def test_create_if_absent_reads_open_when_record_exists(stored, expected):
    snapshot = MagicMock()
    snapshot.to_dict.return_value = stored
    doc = MagicMock()
    doc.create = AsyncMock(side_effect=AlreadyExists("exists"))
    doc.get = AsyncMock(return_value=snapshot)

    result = await FirestoreJobStore(_client_with_doc(doc)).create_if_absent(KEY, BASE)

    assert result is expected
    doc.get.assert_awaited_once_with(field_paths=["open"], retry=job_store._RETRY)


async def test_create_if_absent_fails_open_on_error_without_reading(caplog):
    doc = MagicMock()
    doc.create = AsyncMock(side_effect=ServiceUnavailable("down"))
    doc.get = AsyncMock()

    with caplog.at_level(logging.WARNING):
        result = await FirestoreJobStore(_client_with_doc(doc)).create_if_absent(
            KEY, BASE
        )

    assert result is CreateResult.UNKNOWN
    doc.get.assert_not_awaited()
    [record] = _failure_records(caplog)
    assert record.levelno == logging.WARNING
    assert getattr(record, "operation", None) == "create"
    assert getattr(record, "job_key", None) == KEY
    assert getattr(record, "error_class", None) == "ServiceUnavailable"


async def test_create_if_absent_fails_open_on_timeout(monkeypatch, caplog):
    async def hang(*args, **kwargs):
        await asyncio.sleep(1)

    monkeypatch.setattr(job_store, "CALL_TIMEOUT_SECONDS", 0.01)
    doc = MagicMock()
    doc.create = AsyncMock(side_effect=hang)

    with caplog.at_level(logging.WARNING):
        result = await FirestoreJobStore(_client_with_doc(doc)).create_if_absent(
            KEY, BASE
        )

    assert result is CreateResult.UNKNOWN
    [record] = _failure_records(caplog)
    assert getattr(record, "error_class", None) == "TimeoutError"


async def test_create_if_absent_fails_open_when_read_fails(caplog):
    doc = MagicMock()
    doc.create = AsyncMock(side_effect=AlreadyExists("exists"))
    doc.get = AsyncMock(side_effect=ServiceUnavailable("down"))

    with caplog.at_level(logging.WARNING):
        result = await FirestoreJobStore(_client_with_doc(doc)).create_if_absent(
            KEY, BASE
        )

    assert result is CreateResult.UNKNOWN
    [record] = _failure_records(caplog)
    assert getattr(record, "operation", None) == "get"


# --- Firestore store: record_fact ---


async def test_record_fact_merges_fact_and_base_fields():
    doc = MagicMock()
    doc.set = AsyncMock()

    written = await FirestoreJobStore(_client_with_doc(doc)).record_fact(
        KEY, BASE, "decision", {"kind": "vm_submitted"}
    )

    assert written is True
    doc.set.assert_awaited_once()
    (data,), kwargs = doc.set.await_args
    assert kwargs == {"merge": True, "retry": job_store._RETRY}
    assert data["installation_id"] == 7
    assert data["schema_version"] == 1
    assert data["open"] is True
    assert data["decision"]["kind"] == "vm_submitted"
    assert data["decision"]["source"] == "webhook"
    assert data["decision"]["at"].tzinfo is not None


async def test_record_fact_completed_closes_record_with_given_source():
    doc = MagicMock()
    doc.set = AsyncMock()

    await FirestoreJobStore(_client_with_doc(doc)).record_fact(
        KEY, BASE, "completed", {"conclusion": "success"}, source="reconcile"
    )

    (data,), _ = doc.set.await_args
    assert data["open"] is False
    assert data["completed"]["conclusion"] == "success"
    assert data["completed"]["source"] == "reconcile"


async def test_record_fact_fails_open(caplog):
    doc = MagicMock()
    doc.set = AsyncMock(side_effect=RuntimeError("bug"))

    with caplog.at_level(logging.WARNING):
        result = await FirestoreJobStore(_client_with_doc(doc)).record_fact(
            KEY, BASE, "in_progress", {"runner_name": "runnerforge-111-222-1"}
        )

    assert result is False
    [record] = _failure_records(caplog)
    assert getattr(record, "operation", None) == "record_fact:in_progress"
    assert getattr(record, "error_class", None) == "RuntimeError"


# --- warm-up ---


async def test_warm_up_reads_one_document():
    doc = MagicMock()
    doc.get = AsyncMock()
    client = _client_with_doc(doc)

    await FirestoreJobStore(client).warm_up()

    client.collection.return_value.document.assert_called_once_with("_warmup")
    doc.get.assert_awaited_once_with(retry=job_store._RETRY)


async def test_warm_up_failure_is_logged_not_raised(caplog):
    doc = MagicMock()
    doc.get = AsyncMock(side_effect=ServiceUnavailable("down"))

    with caplog.at_level(logging.WARNING):
        await FirestoreJobStore(_client_with_doc(doc)).warm_up()

    [record] = [r for r in caplog.records if r.message == "Job store warm-up failed"]
    assert getattr(record, "error_class", None) == "ServiceUnavailable"


# --- init / close / get ---


@pytest.fixture
def reset_store(monkeypatch):
    monkeypatch.setattr(job_store, "_client", None)
    monkeypatch.setattr(job_store, "_store", NoopJobStore())
    monkeypatch.setattr(job_store, "_warmup_task", None)


async def test_init_job_store_disabled_keeps_noop(monkeypatch, reset_store, caplog):
    constructor = MagicMock()
    monkeypatch.setattr(job_store, "JOB_STORE", "none")
    monkeypatch.setattr("runnerforge.job_store.firestore.AsyncClient", constructor)

    with caplog.at_level(logging.INFO):
        await job_store.init_job_store()

    constructor.assert_not_called()
    assert isinstance(job_store.get_job_store(), NoopJobStore)
    assert any(
        r.message == "Job store disabled (JOB_STORE=none)" for r in caplog.records
    )


async def test_init_job_store_builds_client_and_warms_up(
    monkeypatch, reset_store, caplog
):
    doc = MagicMock()
    doc.get = AsyncMock()
    client = _client_with_doc(doc)
    constructor = MagicMock(return_value=client)
    monkeypatch.setattr(job_store, "JOB_STORE", "firestore")
    monkeypatch.setattr(job_store, "FIRESTORE_DATABASE", "test-db")
    monkeypatch.setattr("runnerforge.job_store.firestore.AsyncClient", constructor)

    with caplog.at_level(logging.INFO):
        await job_store.init_job_store()
    # The warm-up runs in the background so it never delays startup.
    await job_store._warmup_task

    constructor.assert_called_once_with(
        project=job_store.GCP_PROJECT_ID, database="test-db"
    )
    doc.get.assert_awaited_once()
    assert isinstance(job_store.get_job_store(), FirestoreJobStore)
    assert job_store._client is client
    [ready] = [r for r in caplog.records if r.message == "Job store ready"]
    assert getattr(ready, "database", None) == "test-db"


async def test_init_job_store_without_credentials_keeps_noop(
    monkeypatch, reset_store, caplog
):
    monkeypatch.setattr(job_store, "JOB_STORE", "firestore")
    monkeypatch.setattr(
        "runnerforge.job_store.firestore.AsyncClient",
        MagicMock(side_effect=DefaultCredentialsError("no creds")),
    )

    with caplog.at_level(logging.WARNING):
        await job_store.init_job_store()

    assert isinstance(job_store.get_job_store(), NoopJobStore)
    assert job_store._client is None
    assert any("job store init skipped" in r.message for r in caplog.records)


async def test_close_job_store_closes_open_channel(monkeypatch, reset_store):
    client = MagicMock()
    client._firestore_api_internal.transport.close = AsyncMock()
    monkeypatch.setattr(job_store, "_client", client)
    monkeypatch.setattr(job_store, "_store", FirestoreJobStore(client))

    await job_store.close_job_store()

    client._firestore_api_internal.transport.close.assert_awaited_once()
    assert job_store._client is None
    assert isinstance(job_store.get_job_store(), NoopJobStore)


async def test_close_job_store_without_channel_is_noop(monkeypatch, reset_store):
    client = MagicMock()
    client._firestore_api_internal = None
    monkeypatch.setattr(job_store, "_client", client)

    await job_store.close_job_store()

    assert job_store._client is None


async def test_close_job_store_without_client_is_noop(reset_store):
    await job_store.close_job_store()

    assert job_store._client is None
    assert isinstance(job_store.get_job_store(), NoopJobStore)


async def test_close_job_store_cancels_pending_warm_up(monkeypatch, reset_store):
    task = asyncio.create_task(asyncio.sleep(10))
    monkeypatch.setattr(job_store, "_warmup_task", task)

    await job_store.close_job_store()

    assert task.cancelled()
    assert job_store._warmup_task is None


async def test_close_job_store_after_finished_warm_up(monkeypatch, reset_store):
    task = asyncio.create_task(asyncio.sleep(0))
    await task
    monkeypatch.setattr(job_store, "_warmup_task", task)

    await job_store.close_job_store()

    assert not task.cancelled()
    assert job_store._warmup_task is None


async def _record_without_reopen(doc: MagicMock) -> None:
    await FirestoreJobStore(_client_with_doc(doc)).record_fact(
        KEY, BASE, "preempted", {"phase": "mid_job"}, source="watcher", reopen=False
    )


async def test_record_fact_without_reopen_updates_existing_record():
    """Facts that can land after `completed` must not reopen the record."""
    doc = MagicMock()
    doc.update = AsyncMock()
    doc.create = AsyncMock()
    doc.set = AsyncMock()

    await _record_without_reopen(doc)

    (data,), kwargs = doc.update.await_args
    assert kwargs == {"retry": job_store._RETRY}
    assert "open" not in data
    assert data["preempted"]["phase"] == "mid_job"
    doc.create.assert_not_awaited()
    doc.set.assert_not_awaited()


async def test_record_fact_without_reopen_creates_missing_record_open():
    """A record created by a background fact must still be visible to the
    reconciler's `open == true` query."""
    doc = MagicMock()
    doc.update = AsyncMock(side_effect=NotFound("missing"))
    doc.create = AsyncMock()

    await _record_without_reopen(doc)

    (data,), _ = doc.create.await_args
    assert data["open"] is True
    assert data["installation_id"] == 7


async def test_record_fact_without_reopen_merges_when_created_concurrently():
    doc = MagicMock()
    doc.update = AsyncMock(side_effect=NotFound("missing"))
    doc.create = AsyncMock(side_effect=AlreadyExists("exists"))
    doc.set = AsyncMock()

    await _record_without_reopen(doc)

    (data,), kwargs = doc.set.await_args
    assert kwargs == {"merge": True, "retry": job_store._RETRY}
    assert "open" not in data


# --- reconciler reads and patch ---


class _AsyncSnapshots:
    def __init__(self, snaps):
        self._snaps = iter(snaps)

    def __aiter__(self):
        return self

    async def __anext__(self):
        try:
            return next(self._snaps)
        except StopIteration:
            raise StopAsyncIteration from None


def _snap(doc_id: str, data: dict | None) -> MagicMock:
    snap = MagicMock()
    snap.id = doc_id
    snap.to_dict.return_value = data
    return snap


async def test_noop_store_reads_nothing():
    store = NoopJobStore()

    assert store.enabled is False
    assert await store.list_due(datetime.now(UTC), 10) == []
    assert await store.list_open(10) == []
    assert await store.patch(KEY, {"open": False}) is None


async def test_list_due_queries_open_records_due_earliest_first():
    now = datetime(2026, 10, 30, 12, 0, tzinfo=UTC)
    client = MagicMock()
    query = client.collection.return_value.where.return_value.where.return_value
    final = query.order_by.return_value.limit.return_value
    final.stream = MagicMock(
        return_value=_AsyncSnapshots([_snap("a", {"open": True}), _snap("b", None)])
    )

    store = FirestoreJobStore(client)
    records = await store.list_due(now, 5)

    assert store.enabled is True
    assert records == [("a", {"open": True}), ("b", {})]
    client.collection.assert_called_once_with("jobs")
    first = client.collection.return_value.where.call_args.kwargs["filter"]
    second = query.order_by.call_args
    assert (first.field_path, first.op_string, first.value) == ("open", "==", True)
    due_filter = client.collection.return_value.where.return_value.where.call_args
    assert due_filter.kwargs["filter"].field_path == "next_check_at"
    assert due_filter.kwargs["filter"].op_string == "<="
    assert due_filter.kwargs["filter"].value == now
    assert second.args == ("next_check_at",)
    query.order_by.return_value.limit.assert_called_once_with(5)
    final.stream.assert_called_once_with(retry=job_store._RETRY)


async def test_list_open_queries_open_records():
    client = MagicMock()
    limited = client.collection.return_value.where.return_value.limit.return_value
    limited.stream = MagicMock(return_value=_AsyncSnapshots([_snap("a", {"x": 1})]))

    records = await FirestoreJobStore(client).list_open(500)

    assert records == [("a", {"x": 1})]
    client.collection.return_value.where.return_value.limit.assert_called_once_with(500)


async def test_query_failure_reports_none(caplog):
    client = MagicMock()
    limited = client.collection.return_value.where.return_value.limit.return_value
    limited.stream = MagicMock(side_effect=ServiceUnavailable("down"))

    with caplog.at_level(logging.WARNING):
        records = await FirestoreJobStore(client).list_open(500)

    # Not [], so a caller that deletes on "nothing is busy" can fail closed.
    assert records is None
    # A read: kept out of the write-failure alert.
    assert _failure_records(caplog) == []
    [record] = [r for r in caplog.records if r.message == "Job store read failed"]
    assert getattr(record, "operation", None) == "list_open"
    assert getattr(record, "error_class", None) == "ServiceUnavailable"


async def test_list_due_failure_reads_as_nothing_due():
    client = MagicMock()
    query = client.collection.return_value.where.return_value.where.return_value
    final = query.order_by.return_value.limit.return_value
    final.stream = MagicMock(side_effect=ServiceUnavailable("down"))

    # Nothing is deleted on "nothing due", so failing open is safe here.
    assert await FirestoreJobStore(client).list_due(datetime.now(UTC), 5) == []


async def test_patch_updates_existing_record():
    doc = MagicMock()
    doc.update = AsyncMock()

    await FirestoreJobStore(_client_with_doc(doc)).patch(KEY, {"open": False})

    doc.update.assert_awaited_once_with({"open": False}, retry=job_store._RETRY)


async def test_patch_ignores_missing_record(caplog):
    doc = MagicMock()
    doc.update = AsyncMock(side_effect=NotFound("gone"))

    with caplog.at_level(logging.WARNING):
        await FirestoreJobStore(_client_with_doc(doc)).patch(KEY, {"open": False})

    assert _failure_records(caplog) == []


async def test_patch_fails_open(caplog):
    doc = MagicMock()
    doc.update = AsyncMock(side_effect=ServiceUnavailable("down"))

    with caplog.at_level(logging.WARNING):
        await FirestoreJobStore(_client_with_doc(doc)).patch(KEY, {"open": False})

    [record] = _failure_records(caplog)
    assert getattr(record, "operation", None) == "patch"


# --- capacity pass (ADR-019) ---


async def test_list_open_by_installation_queries_one_installation_oldest_first():
    client = MagicMock()
    by_installation = client.collection.return_value.where.return_value
    final = by_installation.where.return_value.order_by.return_value.limit.return_value
    final.stream = MagicMock(return_value=_AsyncSnapshots([_snap("a", {"x": 1})]))

    records = await FirestoreJobStore(client).list_open_by_installation(7, 20)

    assert records == [("a", {"x": 1})]
    first = client.collection.return_value.where.call_args.kwargs["filter"]
    second = by_installation.where.call_args.kwargs["filter"]
    assert (first.field_path, first.op_string, first.value) == (
        "installation_id",
        "==",
        7,
    )
    assert (second.field_path, second.op_string, second.value) == ("open", "==", True)
    by_installation.where.return_value.order_by.assert_called_once_with("queued_at")
    by_installation.where.return_value.order_by.return_value.limit.assert_called_once_with(
        20
    )


@pytest.mark.parametrize(
    ("rec", "expected_start", "claimable"),
    [
        ({"decision": {"kind": "deferred"}}, 0, True),
        ({"decision": {"kind": "vm_submitted", "start": 1}}, 1, True),
        ({"decision": {"kind": "vm_submitted", "start": 1}}, 0, False),
        ({"decision": {"kind": "deferred"}, "in_progress": {}}, 0, False),
        ({"decision": {"kind": "deferred"}, "completed": {}}, 0, False),
        ({}, 0, True),
    ],
)
def test_claimable(rec, expected_start, claimable):
    assert job_store.claimable(rec, expected_start) is claimable


DECISION = {
    "kind": "vm_submitted",
    "source": "reconcile",
    "start": 1,
    "at": datetime(2026, 11, 1, 12, 0, tzinfo=UTC),
}
NEXT = datetime(2026, 11, 1, 12, 5, tzinfo=UTC)
DEFERRED = {
    "installation_id": 7,
    "decision": {"kind": "deferred", "reason": "limit_concurrency", "active_vms": 2},
    "vm": {"outcome": "failure"},
    "checks": 3,
}
CLAIMED = {
    "installation_id": 7,
    "decision": DECISION,
    "next_check_at": NEXT,
    "checks": 0,
}


def _slot(name: str = f"runnerforge-{KEY}", limit: int | None = 2) -> SlotRequest:
    expires_at = datetime.now(UTC) + timedelta(hours=1)
    return SlotRequest(name, 7, KEY, 4, limit, expires_at, "reconcile")


def _held(*names: str) -> dict:
    now = datetime.now(UTC)
    later = now + timedelta(hours=1)
    return {
        "holders": {
            n: Holder(n, 7, None, 4, "webhook", now, later).to_value() for n in names
        }
    }


async def _claim(db, slot, caps=NO_CAPS) -> Claim:
    return await FirestoreJobStore(db).claim_start(KEY, 0, DECISION, NEXT, slot, caps)


async def test_claim_takes_slot_and_record_together(db, caplog):
    db.jobs[KEY] = DEFERRED

    with caplog.at_level(logging.INFO):
        claim = await _claim(db, _slot())

    assert claim == Claim("claimed", slot_granted=True)
    [transaction] = db.transactions
    assert transaction.max_attempts == 5
    assert db.read_paths == [
        ("capacity", "inst-7"),
        ("capacity", "pool"),
        ("jobs", KEY),
    ]
    # The whole decision is replaced, and the last attempt's verdict is gone.
    assert db.jobs[KEY] == CLAIMED
    for doc in ("inst-7", "pool"):
        assert set(db.docs[doc]["holders"]) == {f"runnerforge-{KEY}"}
    [record] = [r for r in caplog.records if r.message == "Slot decision"]
    assert (record.outcome, record.source) == ("granted", "reconcile")


async def test_claim_installation_full_leaves_the_record(db):
    db.jobs[KEY] = DEFERRED
    db.docs["inst-7"] = _held("a", "b")

    assert await _claim(db, _slot()) == Claim("installation_full")

    assert db.jobs[KEY] == DEFERRED
    assert db.read_paths == [("capacity", "inst-7")]


async def test_claim_pool_full_registers_a_waiter_only(db):
    db.jobs[KEY] = DEFERRED
    db.docs["pool"] = _held("a")

    assert await _claim(db, _slot(), Caps(max_total_vms=1)) == Claim("pool_full")

    assert db.jobs[KEY] == DEFERRED
    assert set(db.docs["pool"]["waiters"]) == {KEY}
    assert set(db.docs["pool"]["holders"]) == {"a"}
    assert "inst-7" not in db.docs


@pytest.mark.parametrize(
    "rec",
    [
        None,
        {"in_progress": {"runner_name": "r"}},
        {"completed": {"conclusion": "success"}},
        # Another run took it.
        {"decision": {**DECISION, "at": NEXT}},
        # This claim's own, but the job runs by now.
        {"decision": DECISION, "in_progress": {"runner_name": "r"}},
    ],
    ids=["missing", "running", "done", "started", "own-running"],
)
@pytest.mark.parametrize("caps", [NO_CAPS, Caps(max_total_vms=1)])
async def test_claim_refuses_records_it_cant_take_and_takes_no_slot(
    db, rec, caps, caplog
):
    if rec is not None:
        db.jobs[KEY] = rec
    db.docs["pool"] = _held("a")
    before = copy.deepcopy(db.collections)

    with caplog.at_level(logging.INFO):
        assert await _claim(db, _slot(), caps) == Claim("moved_on")

    assert db.collections == before
    [record] = [r for r in caplog.records if r.message == "Slot decision"]
    assert record.outcome == "moved_on"


async def test_claim_reports_held_as_not_granted(db):
    db.jobs[KEY] = DEFERRED
    db.docs["pool"] = _held(f"runnerforge-{KEY}")

    assert await _claim(db, _slot()) == Claim("claimed", slot_granted=False)


async def test_claim_without_a_slot_touches_only_the_record(db, caplog):
    db.jobs[KEY] = DEFERRED

    with caplog.at_level(logging.INFO):
        assert await _claim(db, None) == Claim("claimed", slot_granted=False)

    assert db.jobs[KEY] == CLAIMED
    assert db.docs == {} and db.read_paths == [("jobs", KEY)]
    assert not caplog.records


async def test_claim_finds_its_own_earlier_attempt(db):
    """The first try landed but its answer got lost: the owner's second one,
    without a slot, must still start the VM."""
    db.jobs[KEY] = DEFERRED
    await _claim(db, _slot())

    assert await _claim(db, None) == Claim("claimed", slot_granted=False)
    assert db.jobs[KEY] == CLAIMED


async def test_claim_loses_to_a_concurrent_claim(db):
    db.jobs[KEY] = DEFERRED
    store = FirestoreJobStore(db)
    other = {**DECISION, "at": NEXT}

    claims = await asyncio.gather(
        store.claim_start(KEY, 0, DECISION, NEXT, _slot(), NO_CAPS),
        store.claim_start(KEY, 0, other, NEXT, _slot(), NO_CAPS),
    )

    assert sorted(c.outcome for c in claims) == ["claimed", "moved_on"]


async def test_claim_with_a_slot_failing_is_not_a_job_store_write_failure(db, caplog):
    """Contention on the ledger must not fire the job-store alert."""
    db.fail = ServiceUnavailable("down")

    assert await _claim(db, _slot()) == Claim("failed")

    assert _failure_records(caplog) == []
    [record] = [r for r in caplog.records if r.message == "Slot decision"]
    assert (record.outcome, record.error_class) == ("unavailable", "ServiceUnavailable")


async def test_claim_without_a_slot_failing_is_logged(db, caplog):
    db.fail = ServiceUnavailable("down")

    assert await _claim(db, None) == Claim("failed")

    [record] = _failure_records(caplog)
    assert (record.operation, record.job_key) == ("claim_start", KEY)
    assert not [r for r in caplog.records if r.message == "Slot decision"]


async def test_claim_past_its_bound_never_commits(db, monkeypatch):
    monkeypatch.setattr(job_store, "CLAIM_TIMEOUT_SECONDS", 0.01)
    db.jobs[KEY] = DEFERRED
    db.delay = 0.02

    assert await _claim(db, _slot()) == Claim("failed")

    await asyncio.sleep(0.15)
    assert db.jobs[KEY] == DEFERRED and db.docs == {}


async def test_noop_store_claims_and_lists_nothing():
    store = NoopJobStore()
    assert await store.list_open_by_installation(7, 20) == []
    claim = await store.claim_start(KEY, 0, DECISION, NEXT, None, NO_CAPS)
    assert claim == Claim("failed")


# --- writes without base fields (ADR-019 step 4) ---


@pytest.mark.parametrize(("name", "is_open"), [("vm", True), ("completed", False)])
async def test_record_fact_without_base_only_updates(name, is_open):
    """The reconciler and its watchers write facts with no base fields; such
    a write updates the record and never creates one."""
    doc = MagicMock()
    doc.update = AsyncMock()
    doc.set = AsyncMock()

    written = await FirestoreJobStore(_client_with_doc(doc)).record_fact(
        KEY, {}, name, {"outcome": "success"}, source="reconcile"
    )

    assert written is True
    (data,), _ = doc.update.await_args
    assert data["open"] is is_open
    assert data[name]["outcome"] == "success"
    doc.set.assert_not_awaited()


async def test_record_fact_without_base_or_reopen_keeps_open_as_is():
    doc = MagicMock()
    doc.update = AsyncMock()

    await FirestoreJobStore(_client_with_doc(doc)).record_fact(
        KEY, {}, "vm", {"outcome": "success"}, reopen=False
    )

    (data,), _ = doc.update.await_args
    assert "open" not in data


async def test_record_fact_without_base_drops_a_fact_for_a_deleted_record(caplog):
    """A record deleted after an uninstall stays deleted: no stub without an
    installation or an expiry."""
    doc = MagicMock()
    doc.update = AsyncMock(side_effect=NotFound("gone"))
    doc.set = AsyncMock()
    doc.create = AsyncMock()

    with caplog.at_level(logging.INFO):
        written = await FirestoreJobStore(_client_with_doc(doc)).record_fact(
            KEY, {}, "vm", {"outcome": "success"}, reopen=False
        )

    assert written is False
    doc.set.assert_not_awaited()
    doc.create.assert_not_awaited()
    [record] = [
        r for r in caplog.records if r.message == "Job record gone, fact dropped"
    ]
    assert (record.job_key, record.fact) == (KEY, "vm")


# --- delete_by_installation ---


def _purge_client(snaps) -> tuple[MagicMock, MagicMock]:
    client = MagicMock()
    query = client.collection.return_value.where.return_value.select.return_value
    query.limit.return_value.stream = MagicMock(return_value=_AsyncSnapshots(snaps))
    batch = MagicMock()
    batch.commit = AsyncMock()
    client.batch.return_value = batch
    return client, batch


async def test_delete_by_installation_deletes_one_page_in_one_commit():
    snaps = [_snap("a", {}), _snap("b", {})]
    client, batch = _purge_client(snaps)

    count = await FirestoreJobStore(client).delete_by_installation(7, 200)

    assert count == 2
    where = client.collection.return_value.where.call_args.kwargs["filter"]
    assert (where.field_path, where.op_string, where.value) == (
        "installation_id",
        "==",
        7,
    )
    client.collection.return_value.where.return_value.select.assert_called_once_with(
        ["installation_id"]
    )
    client.collection.return_value.where.return_value.select.return_value.limit.assert_called_once_with(
        200
    )
    assert [c.args[0] for c in batch.delete.call_args_list] == [
        s.reference for s in snaps
    ]
    batch.commit.assert_awaited_once()


async def test_delete_by_installation_with_nothing_left_commits_nothing():
    client, batch = _purge_client([])

    assert await FirestoreJobStore(client).delete_by_installation(7, 200) == 0
    batch.commit.assert_not_awaited()


async def test_delete_by_installation_failure_reports_none(caplog):
    client, batch = _purge_client([_snap("a", {})])
    batch.commit = AsyncMock(side_effect=ServiceUnavailable("down"))

    with caplog.at_level(logging.WARNING):
        assert await FirestoreJobStore(client).delete_by_installation(7, 200) is None

    [record] = [r for r in caplog.records if r.message == "Job store write failed"]
    assert record.operation == "delete_by_installation"


async def test_noop_store_deletes_nothing():
    assert await job_store.NoopJobStore().delete_by_installation(7, 200) == 0
