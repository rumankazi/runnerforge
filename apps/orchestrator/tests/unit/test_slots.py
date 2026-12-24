import asyncio
import copy
import gc
import logging
from datetime import UTC, datetime, timedelta

import pytest

from runnerforge import slots
from runnerforge.models import RunnerForgeVmLabels, VmInfo
from runnerforge.slots import (
    ADOPTED_MIN_TTL,
    EXPIRY_SLACK,
    LEASE_GRACE,
    LEDGER_VERSION,
    NO_CAPS,
    RELEASE_HOLD,
    TOMBSTONE_TTL,
    UNKNOWN_VCPUS,
    WAITER_TTL,
    Caps,
    Deferral,
    FirestoreSlotLedger,
    Holder,
    Ledger,
    NoopSlotLedger,
    Released,
    SlotRequest,
    Waiter,
    decide,
    holder_from_value,
    installation_doc,
    machine_vcpus,
    release,
    released_from_value,
    repair,
    waiter_from_value,
)

NOW = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)
LIFETIME = timedelta(hours=6, minutes=15)


def _holder(name: str, iid: int | None = 7, vcpus: int = 4, **kw) -> Holder:
    return Holder(
        name,
        iid,
        kw.get("job_key", "1-2-1"),
        vcpus,
        kw.get("source", "webhook"),
        kw.get("at", NOW - timedelta(minutes=10)),
        kw.get("expires_at", NOW + timedelta(hours=1)),
    )


def _req(name: str = "runnerforge-1-2-1", **kw) -> SlotRequest:
    return SlotRequest(
        name,
        kw.get("iid", 7),
        kw.get("job_key", "1-2-1"),
        kw.get("vcpus", 4),
        kw.get("limit"),
        kw.get("expires_at", NOW + timedelta(hours=1)),
        kw.get("source", "webhook"),
        kw.get("queued_at"),
    )


def _waiter(vcpus: int = 4, **kw) -> Waiter:
    return Waiter(
        kw.get("iid", 8),
        vcpus,
        kw.get("queued_at", NOW - timedelta(minutes=20)),
        kw.get("seen_at", NOW - timedelta(minutes=1)),
    )


def _live_req(name: str = "runnerforge-1-2-1", **kw) -> SlotRequest:
    """For the adapter, which runs on the wall clock."""
    return _req(name, expires_at=datetime.now(UTC) + timedelta(hours=1), **kw)


def _vm(name: str, *, iid: str = "7", status: str = "RUNNING", **kw) -> VmInfo:
    return VmInfo(
        name=name,
        creation_timestamp=kw.get("created", NOW - timedelta(minutes=30)),
        labels=RunnerForgeVmLabels(
            runner="runnerforge",
            job_id=kw.get("job_id", "2"),
            run_id="1",
            run_attempt="1",
            installation_id=iid,
        ),
        status=status,
        machine_type=kw.get("machine_type", "n2-standard-4"),
    )


def _vcpus(machine_type: str) -> int:
    return machine_vcpus(machine_type, None)


# --- pure helpers ---


@pytest.mark.parametrize(
    ("machine_type", "known", "expected"),
    [
        ("n2-standard-4", None, 4),
        ("e2-small", 2, 2),
        ("e2-small", None, UNKNOWN_VCPUS),
        ("n2-standard-4", 8, 8),
    ],
)
def test_machine_vcpus(machine_type, known, expected):
    assert machine_vcpus(machine_type, known) == expected


def test_installation_doc():
    assert installation_doc(42) == "inst-42"


def test_holder_round_trips():
    holder = _holder("vm")
    assert holder.parsed
    assert holder_from_value("vm", holder.to_value()) == holder
    # Adopted from a VM whose installation label doesn't parse.
    unknown = _holder("vm", iid=None)
    assert holder_from_value("vm", unknown.to_value()) == unknown


@pytest.mark.parametrize(
    "value",
    [
        None,
        "garbage",
        {},
        {"vcpus": 4, "at": NOW, "expires_at": NOW},
        {"installation_id": True, "vcpus": 4, "at": NOW, "expires_at": NOW},
        {"installation_id": 7, "vcpus": -1, "at": NOW, "expires_at": NOW},
        {"installation_id": 7, "vcpus": 4, "at": "x", "expires_at": NOW},
        {"installation_id": 7, "vcpus": 4, "at": NOW, "expires_at": None},
        {"installation_id": 7, "vcpus": 4, "at": NOW, "expires_at": NOW, "job_key": 1},
    ],
)
def test_unparseable_holder_counts_as_largest_vm_and_keeps_its_value(value):
    holder = holder_from_value("vm", value)
    assert (holder.installation_id, holder.vcpus, holder.at) == (None, 16, None)
    assert not holder.parsed
    assert holder.to_value() is value
    assert not holder.expired(NOW)


def test_holder_without_source_reads_as_unknown():
    value = {"installation_id": 7, "vcpus": 4, "at": NOW, "expires_at": NOW}
    holder = holder_from_value("vm", value)
    assert (holder.source, holder.job_key) == ("unknown", None)
    assert holder.expired(NOW)


def test_released_parse():
    released = Released(7, 4, NOW)
    assert released_from_value(released.to_value()) == released
    assert released_from_value({"released_at": NOW, "vcpus": -3}) == Released(
        None, 0, NOW
    )
    assert released_from_value({"vcpus": 4}) is None
    assert released_from_value("x") is None


def test_released_counts_for_the_hold_unless_gone():
    assert Released(7, 4, NOW).counts(NOW + RELEASE_HOLD - timedelta(seconds=1))
    assert not Released(7, 4, NOW).counts(NOW + RELEASE_HOLD)
    assert not Released(7, 4, NOW, gone=True).counts(NOW)


# --- decide ---


def test_decide_grants_and_records_the_holder():
    decision = decide({}, _req(), NOW)
    assert decision.outcome == "granted" and decision.changed
    [holder] = decision.holders.values()
    assert (holder.vm_name, holder.installation_id, holder.at) == (
        "runnerforge-1-2-1",
        7,
        NOW,
    )


def test_decide_reports_a_held_vm_without_change():
    holders = {"runnerforge-1-2-1": _holder("runnerforge-1-2-1")}
    decision = decide(holders, _req(), NOW, limit=1)
    assert (decision.outcome, decision.changed) == ("held", False)


def test_decide_installation_full_at_the_limit():
    holders = {"a": _holder("a"), "b": _holder("b")}
    assert decide(holders, _req(), NOW, limit=2).outcome == "installation_full"
    assert decide(holders, _req(), NOW, limit=3).outcome == "granted"


def test_decide_drops_expired_holders_first():
    holders = {"old": _holder("old", expires_at=NOW), "b": _holder("b")}
    decision = decide(holders, _req(), NOW, limit=2)
    assert decision.outcome == "granted"
    assert set(decision.holders) == {"b", "runnerforge-1-2-1"}
    full = decide({"old": _holder("old", expires_at=NOW)}, _req(), NOW, limit=0)
    assert (full.outcome, full.changed) == ("installation_full", True)


def test_decide_vm_cap_counts_released_vms_in_their_hold():
    caps = Caps(max_total_vms=2)
    holders = {"a": _holder("a")}
    held = {"b": Released(7, 4, NOW - timedelta(seconds=30))}
    assert decide(holders, _req(), NOW, caps=caps, released=held).outcome == (
        "pool_full"
    )
    gone = {"b": Released(7, 4, NOW - timedelta(seconds=30), gone=True)}
    assert decide(holders, _req(), NOW, caps=caps, released=gone).outcome == "granted"


def test_decide_vcpu_cap():
    holders = {"a": _holder("a", vcpus=28)}
    assert (
        decide(holders, _req(vcpus=4), NOW, caps=Caps(max_total_vcpus=32)).outcome
        == "granted"
    )
    assert (
        decide(holders, _req(vcpus=8), NOW, caps=Caps(max_total_vcpus=32)).outcome
        == "pool_full"
    )


def test_decide_caps_off_never_fill():
    holders = {str(n): _holder(str(n), vcpus=16) for n in range(50)}
    assert decide(holders, _req(), NOW, caps=NO_CAPS).outcome == "granted"


def test_decide_prunes_old_tombstones_and_regrants_a_released_name():
    released = {
        "runnerforge-1-2-1": Released(7, 4, NOW - timedelta(minutes=1)),
        "ancient": Released(7, 4, NOW - TOMBSTONE_TTL),
    }
    decision = decide({}, _req(), NOW, released=released)
    assert decision.outcome == "granted"
    assert decision.released == {}
    held = decide({"runnerforge-1-2-1": _holder("x")}, _req(), NOW, released=released)
    assert (held.outcome, held.changed) == ("held", True)


# --- caps and waiters ---


def test_caps_enabled_and_too_big():
    assert not NO_CAPS.enabled and not NO_CAPS.too_big(1000)
    assert Caps(max_total_vms=1).enabled and not Caps(max_total_vms=1).too_big(1000)
    vcpus = Caps(max_total_vcpus=8)
    assert vcpus.enabled
    assert (vcpus.too_big(8), vcpus.too_big(9)) == (False, True)


@pytest.mark.parametrize(
    ("caps", "outcome"),
    [
        # One holder and one waiter of 4 vCPUs each, and a request for 4.
        (Caps(max_total_vms=2), "pool_full"),
        (Caps(max_total_vms=3), "granted"),
        (Caps(max_total_vcpus=11), "pool_full"),
        (Caps(max_total_vcpus=12), "granted"),
    ],
)
def test_decide_webhook_leaves_room_for_waiters(caps, outcome):
    decision = decide(
        {"a": _holder("a")}, _req(), NOW, caps=caps, waiters={"w": _waiter()}
    )
    assert decision.outcome == outcome


def test_decide_reconcile_ignores_waiters():
    decision = decide(
        {},
        _req(source="reconcile"),
        NOW,
        caps=Caps(max_total_vms=1),
        waiters={"w": _waiter()},
    )
    assert decision.outcome == "granted"
    assert set(decision.waiters) == {"w"}


def test_decide_own_waiter_doesnt_block_it():
    decision = decide(
        {}, _req(), NOW, caps=Caps(max_total_vms=1), waiters={"1-2-1": _waiter()}
    )
    assert (decision.outcome, decision.waiters) == ("granted", {})


def test_decide_pool_full_registers_a_waiter_and_keeps_its_place():
    caps, holders = Caps(max_total_vms=1), {"a": _holder("a")}
    queued_at = NOW - timedelta(minutes=2)
    first = decide(holders, _req(queued_at=queued_at), NOW, caps=caps)
    assert (first.outcome, first.changed) == ("pool_full", True)
    assert first.waiters == {"1-2-1": Waiter(7, 4, queued_at, NOW)}
    later = NOW + timedelta(minutes=5)
    again = decide(
        holders, _req(queued_at=later), later, caps=caps, waiters=first.waiters
    )
    assert again.waiters == {"1-2-1": Waiter(7, 4, queued_at, later)}
    unknown = decide(holders, _req(), NOW, caps=caps)
    assert unknown.waiters["1-2-1"].queued_at == NOW


def test_decide_grant_and_held_clear_the_waiter():
    waiters = {"1-2-1": _waiter(), "w": _waiter()}
    held = decide({"runnerforge-1-2-1": _holder("x")}, _req(), NOW, waiters=waiters)
    assert (held.outcome, held.changed, set(held.waiters)) == ("held", True, {"w"})
    granted = decide({}, _req(), NOW, waiters=waiters)
    assert (granted.outcome, set(granted.waiters)) == ("granted", {"w"})


def test_decide_stale_waiters_dont_count():
    stale = {"w": _waiter(seen_at=NOW - WAITER_TTL)}
    decision = decide({}, _req(), NOW, caps=Caps(max_total_vms=1), waiters=stale)
    assert (decision.outcome, decision.waiters) == ("granted", {})


def test_decide_caps_off_ignores_waiters():
    waiters = {str(n): _waiter() for n in range(50)}
    decision = decide({}, _req(), NOW, waiters=waiters)
    assert (decision.outcome, decision.waiters) == ("granted", waiters)


@pytest.mark.parametrize(
    "value",
    [
        None,
        {"vcpus": "4", "queued_at": NOW, "seen_at": NOW},
        {"vcpus": -1, "queued_at": NOW, "seen_at": NOW},
        {"vcpus": 4, "queued_at": None, "seen_at": NOW},
        {"vcpus": 4, "queued_at": NOW},
    ],
)
def test_waiter_parse_is_tolerant(value):
    assert waiter_from_value(value) is None
    assert waiter_from_value(_waiter().to_value()) == _waiter()


# --- release ---


def test_release_moves_the_holder_to_released_and_frees_the_installation():
    ledger = Ledger(
        pool={"vm": _holder("vm", vcpus=8)},
        installations={7: {"vm": _holder("vm", vcpus=8)}},
    )
    assert release(ledger, "vm", 7, NOW) == (True, True)
    assert ledger.pool == {} and ledger.installations[7] == {}
    assert ledger.released["vm"] == Released(7, 8, NOW)


def test_release_leaves_another_installations_pool_holder():
    ledger = Ledger(pool={"vm": _holder("vm", iid=8)})
    assert release(ledger, "vm", 7, NOW) == (False, False)
    assert "vm" in ledger.pool and ledger.released == {}


def test_release_of_an_unheld_name_leaves_a_tombstone_once_if_owned():
    ledger = Ledger()
    assert release(ledger, "vm", 7, NOW, owned=True) == (False, True)
    assert ledger.released["vm"] == Released(7, 0, NOW)
    again = release(ledger, "vm", 7, NOW + timedelta(minutes=1), owned=True)
    assert again == (False, False)
    assert ledger.released["vm"].released_at == NOW


def test_release_of_an_unheld_name_nobody_proved_writes_nothing():
    """Any installation can send a `completed` naming a runner that doesn't
    exist: it must not add VMs to the pool's count."""
    ledger = Ledger(installations={7: {"vm": _holder("vm")}})
    assert release(ledger, "vm", 7, NOW) == (True, False)
    assert ledger.released == {} and ledger.installations[7] == {}


def test_release_takes_an_unparseable_holder():
    ledger = Ledger(pool={"vm": holder_from_value("vm", "garbage")})
    assert release(ledger, "vm", 7, NOW) == (False, True)
    assert ledger.released["vm"].vcpus == UNKNOWN_VCPUS


# --- repair ---


def _repair(ledger, vms, deleted=frozenset(), listed_at=NOW):
    return repair(
        ledger,
        vms,
        set(deleted),
        listed_at,
        NOW,
        vcpus_of=_vcpus,
        vm_lifetime=LIFETIME,
    )


def test_repair_adopts_unheld_listed_vms():
    plan = _repair(
        Ledger(),
        [
            _vm("a"),
            _vm("b", status="TERMINATED", machine_type="e2-small", iid="x"),
            _vm("c", status="STOPPING"),
        ],
    )
    assert plan.adopted == 2 and plan.pool_changed
    a, b = plan.ledger.pool["a"], plan.ledger.pool["b"]
    assert (a.installation_id, a.job_key, a.vcpus, a.source) == (
        7,
        "1-2-1",
        4,
        "adopted",
    )
    assert a.expires_at == NOW - timedelta(minutes=30) + LIFETIME + EXPIRY_SLACK
    assert (b.installation_id, b.vcpus) == (None, UNKNOWN_VCPUS)
    assert "c" not in plan.ledger.pool
    assert plan.ledger.installations == {7: {"a": a}}
    assert plan.installations_changed == {7}


def test_repair_adopted_expiry_has_a_floor():
    created = NOW - LIFETIME - EXPIRY_SLACK
    plan = _repair(Ledger(), [_vm("a", created=created, job_id="")])
    holder = plan.ledger.pool["a"]
    assert holder.expires_at == NOW + ADOPTED_MIN_TTL
    assert holder.job_key is None


def test_repair_keeps_listed_and_young_holders_and_drops_the_rest():
    ledger = Ledger(
        pool={
            "listed": _holder("listed", at=NOW - timedelta(hours=1)),
            "young": _holder("young", at=NOW - LEASE_GRACE),
            "gone": _holder("gone", at=NOW - LEASE_GRACE - timedelta(seconds=1)),
            "poison": holder_from_value("poison", "x"),
        }
    )
    plan = _repair(ledger, [_vm("listed", status="STOPPING")])
    assert set(plan.ledger.pool) == {"listed", "young"}
    assert (plan.dropped, plan.adopted) == (2, 0)


def test_repair_releases_vms_this_run_deleted():
    ledger = Ledger(pool={"a": _holder("a", vcpus=8)})
    plan = _repair(ledger, [_vm("a"), _vm("b")], deleted={"a", "b"})
    assert plan.ledger.pool == {}
    assert plan.ledger.released == {
        "a": Released(7, 8, NOW),
        "b": Released(None, 0, NOW),
    }
    assert plan.dropped == 1 and plan.pool_changed
    # Its `completed` webhook released it before the listing, which still
    # showed it: this run deleted it again, and it still counts.
    counting = Released(7, 8, NOW - timedelta(seconds=40))
    plan = _repair(Ledger(released={"b": counting}), [_vm("b")], deleted={"b"})
    assert plan.ledger.released == {"b": counting}
    # Released by its `completed` webhook already: the tombstone stays as is.
    earlier = Released(7, 8, NOW - timedelta(seconds=5), gone=True)
    plan = _repair(Ledger(released={"b": earlier}), [], deleted={"b"})
    assert plan.ledger.released == {"b": earlier}
    assert not plan.pool_changed


def test_repair_never_adopts_a_name_released_around_the_listing():
    just_released = {"a": Released(7, 4, NOW - RELEASE_HOLD + timedelta(seconds=1))}
    plan = _repair(Ledger(released=dict(just_released)), [_vm("a")])
    assert plan.ledger.pool == {} and plan.adopted == 0
    assert not plan.pool_changed
    # Released long before the listing and still running: its delete failed.
    long_ago = {"a": Released(7, 4, NOW - RELEASE_HOLD)}
    plan = _repair(Ledger(released=dict(long_ago)), [_vm("a")])
    assert set(plan.ledger.pool) == {"a"} and plan.ledger.released == {}


def test_repair_keeps_counting_a_vm_released_after_the_listing():
    """The listing can't show a VM made, or released, after it was taken."""
    later = Released(7, 4, NOW + timedelta(seconds=30))
    plan = _repair(Ledger(released={"a": later}), [])
    assert plan.ledger.released == {"a": later}
    assert not plan.pool_changed


def test_repair_marks_unlisted_tombstones_gone_and_prunes_old_ones():
    ledger = Ledger(
        released={
            "gone": Released(7, 4, NOW),
            "known": Released(7, 4, NOW, gone=True),
            "old": Released(7, 4, NOW - TOMBSTONE_TTL),
        }
    )
    plan = _repair(ledger, [])
    assert plan.ledger.released == {
        "gone": Released(7, 4, NOW, gone=True),
        "known": Released(7, 4, NOW, gone=True),
    }
    assert plan.pool_changed
    unchanged = _repair(Ledger(released={"k": Released(7, 4, NOW, gone=True)}), [])
    assert not unchanged.pool_changed


def test_repair_replaces_an_unparseable_holder_of_a_listed_vm():
    plan = _repair(Ledger(pool={"a": holder_from_value("a", "x")}), [_vm("a")])
    assert plan.ledger.pool["a"].source == "adopted" and plan.adopted == 1


def test_repair_rebuilds_installation_documents():
    in_flight = _holder("flight", iid=7, at=NOW - timedelta(minutes=1))
    ledger = Ledger(
        pool={"a": _holder("a", iid=7)},
        installations={
            7: {
                "a": _holder("a", iid=7),
                "flight": in_flight,
                "stale": _holder("stale", iid=7, at=NOW - timedelta(hours=1)),
                "deleted": _holder("deleted", iid=7, at=NOW),
                "released": _holder("released", iid=7, at=NOW),
                "poison": holder_from_value("poison", "x"),
            },
            8: {},
            9: {"old": _holder("old", iid=9, at=NOW - timedelta(hours=1))},
        },
        released={"released": Released(7, 4, NOW)},
    )
    plan = _repair(ledger, [_vm("a")], deleted={"deleted"})
    assert plan.ledger.installations == {
        7: {"a": _holder("a", iid=7), "flight": in_flight},
    }
    assert plan.installations_changed == {7}
    # Holding nothing: deleted, so an uninstalled installation's ID goes too.
    assert plan.installations_emptied == {8, 9}


def test_repair_of_a_current_ledger_changes_nothing():
    holder = _holder("a")
    ledger = Ledger(pool={"a": holder}, installations={7: {"a": holder}})
    plan = _repair(ledger, [_vm("a")])
    assert not plan.pool_changed and not plan.installations_changed


# --- Firestore adapter, against an in-memory fake ---


DEFER = Deferral(
    "jobs",
    "1-2-1",
    {"installation_id": 7},
    {"kind": "deferred", "machine_type": "n2-standard-4", "spot": True},
)


def _ledger(db) -> FirestoreSlotLedger:
    return FirestoreSlotLedger(db)  # type: ignore[arg-type]


def _live(name: str, iid: int = 7) -> dict:
    now = datetime.now(UTC)
    return _holder(
        name, iid=iid, at=now, expires_at=now + timedelta(hours=1)
    ).to_value()


async def test_acquire_unlimited_takes_only_the_pool(db, caplog):
    with caplog.at_level(logging.INFO):
        result = await _ledger(db).acquire(_live_req(vcpus=4), NO_CAPS, DEFER)
    assert result.outcome == "granted"
    assert (result.holders, result.vcpus_held, result.installation_holders) == (
        1,
        4,
        None,
    )
    assert [t.max_attempts for t in db.transactions] == [5]
    assert db.read_paths == [("capacity", "pool")]
    pool = db.docs["pool"]
    assert pool["version"] == LEDGER_VERSION
    assert pool["holders"]["runnerforge-1-2-1"]["installation_id"] == 7
    assert pool["waiters"] == {}
    assert "inst-7" not in db.docs and db.jobs == {}
    [record] = [r for r in caplog.records if r.message == "Slot decision"]
    assert (record.levelno, record.outcome, record.source) == (
        logging.INFO,
        "granted",
        "webhook",
    )


async def test_acquire_is_one_transaction_inst_then_pool(db):
    result = await _ledger(db).acquire(_live_req(limit=2), NO_CAPS, DEFER)
    assert (result.outcome, result.installation_holders, result.holders) == (
        "granted",
        1,
        1,
    )
    assert len(db.transactions) == 1
    assert db.read_paths == [("capacity", "inst-7"), ("capacity", "pool")]
    assert set(db.docs["inst-7"]["holders"]) == {"runnerforge-1-2-1"}
    assert db.docs["inst-7"]["installation_id"] == 7
    # A redelivery: held at both levels, nothing rewritten.
    before = copy.deepcopy(db.docs)
    again = await _ledger(db).acquire(_live_req(limit=2), NO_CAPS, DEFER)
    assert again.outcome == "held" and db.docs == before


async def test_acquire_installation_full_writes_the_deferral_and_skips_the_pool(db):
    db.docs["inst-7"] = {"holders": {"a": _live("a"), "b": _live("b")}}
    db.jobs["1-2-1"] = {"open": True, "decision": {"kind": "vm_submitted"}, "x": 1}
    result = await _ledger(db).acquire(_live_req(limit=2), NO_CAPS, DEFER)
    assert (result.outcome, result.installation_holders) == ("installation_full", 2)
    # The installation's document isn't locked for a refusal.
    assert db.plain_reads == [("capacity", "inst-7")]
    assert db.read_paths == [("jobs", "1-2-1")]
    assert "pool" not in db.docs
    rec = db.jobs["1-2-1"]
    at = rec["decision"].pop("at")
    assert abs((datetime.now(UTC) - at).total_seconds()) < 5
    assert rec == {
        "installation_id": 7,
        "open": True,
        "x": 1,
        "decision": {
            "kind": "deferred",
            "machine_type": "n2-standard-4",
            "spot": True,
            "reason": "limit_concurrency",
            "active_vms": 2,
            "source": "webhook",
        },
    }


async def test_acquire_installation_full_saves_dropped_expired_holders(db):
    expired = _holder("old", expires_at=datetime.now(UTC)).to_value()
    db.docs["inst-7"] = {"holders": {"a": _live("a"), "old": expired}}
    result = await _ledger(db).acquire(_live_req(limit=1), NO_CAPS, DEFER)
    assert result.outcome == "installation_full"
    assert set(db.docs["inst-7"]["holders"]) == {"a"}
    # The job last: every transaction takes its documents in one order.
    assert db.read_paths == [("capacity", "inst-7"), ("jobs", "1-2-1")]


@pytest.mark.parametrize("held", [False, True])
async def test_acquire_pool_full_writes_deferral_and_waiter_and_no_installation_holder(
    db, held
):
    holders = {"runnerforge-1-2-1": _live("runnerforge-1-2-1")} if held else {}
    db.docs["inst-7"] = {"holders": holders}
    db.docs["pool"] = {"holders": {"a": _live("a", iid=8)}}
    queued_at = datetime.now(UTC) - timedelta(minutes=1)
    result = await _ledger(db).acquire(
        _live_req(limit=2, queued_at=queued_at), Caps(max_total_vms=1), DEFER
    )
    assert result.outcome == "pool_full"
    # Untouched: there is no slot to give back.
    assert db.docs["inst-7"] == {"holders": holders}
    assert set(db.docs["pool"]["holders"]) == {"a"}
    assert db.docs["pool"]["waiters"]["1-2-1"]["queued_at"] == queued_at
    decision = db.jobs["1-2-1"]["decision"]
    assert (decision["kind"], decision["reason"]) == ("deferred", "pool_full")
    # Not the pool's count: that is other tenants' use.
    assert "active_vms" not in decision


async def test_acquire_deferral_creates_a_missing_record(db):
    await _ledger(db).acquire(_live_req(limit=0), NO_CAPS, DEFER)
    assert db.jobs["1-2-1"]["open"] is True
    assert db.jobs["1-2-1"]["installation_id"] == 7


@pytest.mark.parametrize(
    "rec",
    [
        {"completed": {"conclusion": "success"}},
        {"in_progress": {"runner_name": "r"}},
        {"open": False},
        {"decision": {"kind": "vm_submitted", "start": 1}},
    ],
    ids=["completed", "in-progress", "closed", "started-by-the-reconciler"],
)
async def test_acquire_writes_nothing_for_a_job_that_moved_on(db, rec):
    db.docs["pool"] = {"holders": {"a": _live("a", iid=8)}}
    db.jobs["1-2-1"] = rec
    before = copy.deepcopy(db.collections)
    result = await _ledger(db).acquire(_live_req(), Caps(max_total_vms=1), DEFER)
    assert result.outcome == "moved_on"
    assert db.collections == before


@pytest.mark.parametrize("level", ["inst-7", "pool"])
async def test_acquire_heals_a_holder_missing_at_one_level_and_reports_held(db, level):
    """This call didn't take the slot, so a later failure mustn't release it."""
    db.docs[level] = {"holders": {"runnerforge-1-2-1": _live("runnerforge-1-2-1")}}
    result = await _ledger(db).acquire(_live_req(limit=2), NO_CAPS, DEFER)
    assert result.outcome == "held"
    for doc in ("inst-7", "pool"):
        assert set(db.docs[doc]["holders"]) == {"runnerforge-1-2-1"}


async def _burst(ledgers: list[FirestoreSlotLedger], limit: int | None) -> list:
    return await asyncio.gather(
        *(
            ledger.acquire(
                _live_req(f"vm-{n}", job_key=f"job-{n}", limit=limit),
                NO_CAPS,
                Deferral("jobs", f"job-{n}", {}, {"kind": "deferred"}),
            )
            for n, ledger in enumerate(ledgers)
        )
    )


async def test_three_concurrent_acquires_under_a_limit_of_two(db):
    # On three instances: within one they take turns.
    results = await _burst([_ledger(db) for _ in range(3)], 2)
    assert sorted(r.outcome for r in results) == [
        "granted",
        "granted",
        "installation_full",
    ]
    # They did collide: a transaction ran more than once.
    assert max(t.attempts for t in db.transactions) > 1
    assert len(db.docs["inst-7"]["holders"]) == len(db.docs["pool"]["holders"]) == 2
    [deferred] = [n for n, r in enumerate(results) if r.outcome != "granted"]
    assert set(db.jobs) == {f"job-{deferred}"}


@pytest.mark.parametrize(("limit", "granted"), [(2, 2), (None, 10)])
async def test_a_burst_on_one_instance_never_collides(db, limit, granted):
    results = await _burst([_ledger(db)] * 10, limit)
    outcomes = [r.outcome for r in results]
    assert outcomes.count("granted") == granted
    assert outcomes.count("installation_full") == 10 - granted
    assert {t.attempts for t in db.transactions} == {1}
    # Past the limit, only the job's own record is taken in a transaction.
    assert db.read_paths.count(("capacity", "inst-7")) == (2 if limit else 0)
    assert len(db.jobs) == 10 - granted


async def test_waiting_for_a_turn_counts_towards_the_bound(db):
    ledger = _ledger(db)
    async with ledger._gate("inst-7"):
        result = await ledger.acquire(_live_req(limit=2), NO_CAPS, DEFER, 0.01)
    assert (result.outcome, result.error_class) == ("unavailable", "TimeoutError")
    assert db.transactions == []
    # Its place in line is gone too.
    again = await ledger.acquire(_live_req(limit=2), NO_CAPS, DEFER)
    assert again.outcome == "granted"


async def test_a_read_that_loses_a_lock_conflict_is_retried(db):
    db.docs["pool"] = {"holders": {"a": _live("a")}}
    db.aborted_reads = 2
    result = await _ledger(db).apply_repair(
        [_vm("a")], set(), datetime.now(UTC), vcpus_of=_vcpus, vm_lifetime=LIFETIME
    )
    assert result is not None and result.holders == 1
    assert len(db.transactions) == 3


async def test_lock_conflicts_are_retried_a_bounded_number_of_times(db, monkeypatch):
    monkeypatch.setattr(slots, "RETRY_JITTER_SECONDS", 0)
    db.aborted_reads = 100
    result = await _ledger(db).acquire(_live_req(), NO_CAPS, DEFER)
    assert (result.outcome, result.error_class) == ("unavailable", "Aborted")
    assert len(db.transactions) == slots.MAX_ATTEMPTS


async def test_a_lock_conflict_past_the_bound_is_not_retried(db, monkeypatch):
    monkeypatch.setattr(slots, "RELEASE_TIMEOUT_SECONDS", 0.01)
    db.delay = 0.03
    db.aborted_reads = 1
    await _ledger(db).release("vm", 7)
    await asyncio.sleep(0.1)
    assert slots._background == set() and len(db.transactions) == 1


async def test_acquire_failure_is_unavailable_and_logged_by_class(db, caplog):
    db.fail = RuntimeError("secret detail")
    with caplog.at_level(logging.INFO):
        result = await _ledger(db).acquire(_live_req(), NO_CAPS, DEFER)
    assert (result.outcome, result.error_class) == ("unavailable", "RuntimeError")
    [record] = [r for r in caplog.records if r.message == "Slot decision"]
    assert record.levelno == logging.WARNING
    assert "secret detail" not in caplog.text


@pytest.mark.parametrize("doc", ["pool", "inst-7"])
async def test_acquire_refuses_a_newer_ledger(db, doc):
    newer = {"version": LEDGER_VERSION + 1, "holders": {}}
    db.docs[doc] = dict(newer)
    result = await _ledger(db).acquire(_live_req(limit=2), NO_CAPS, DEFER)
    assert (result.outcome, result.error_class) == ("unavailable", "NewerLedger")
    assert db.docs == {doc: newer}


async def test_sync_waiters_refuses_a_newer_ledger(db, caplog):
    newer = {"version": LEDGER_VERSION + 1, "waiters": {"gone": _live_waiter(6)}}
    db.docs["pool"] = copy.deepcopy(newer)
    await _ledger(db).sync_waiters({"new": _waiter()}, datetime.now(UTC))
    assert db.docs["pool"] == newer
    [record] = [r for r in caplog.records if r.message == "Slot waiters sync failed"]
    assert record.error_class == "NewerLedger"


async def test_acquire_past_its_bound_never_commits(db):
    """The webhook has answered without the slot by then: a deferral landing
    now would contradict it."""
    db.delay = 0.05
    result = await _ledger(db).acquire(_live_req(), NO_CAPS, DEFER, 0.01)
    assert (result.outcome, result.error_class) == ("unavailable", "TimeoutError")
    assert len(slots._background) == 1
    await asyncio.sleep(0.1)
    assert slots._background == set()
    assert db.docs == {} and db.transactions[0].writes != []


async def test_a_cancelled_acquire_never_commits(db):
    db.delay = 0.05
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.01):
            await _ledger(db).acquire(_live_req(), NO_CAPS, DEFER)
    await asyncio.sleep(0.1)
    assert slots._background == set() and db.docs == {}


async def test_release_past_its_bound_still_commits(db, monkeypatch):
    monkeypatch.setattr(slots, "RELEASE_TIMEOUT_SECONDS", 0.01)
    db.docs["pool"] = {"holders": {"vm": _live("vm")}}
    db.delay = 0.03
    await _ledger(db).release("vm", 7)
    assert "vm" in db.docs["pool"]["holders"]
    await asyncio.sleep(0.15)
    assert db.docs["pool"]["holders"] == {}


async def test_a_bounded_call_that_fails_later_is_not_reported_twice(db, monkeypatch):
    monkeypatch.setattr(slots, "RELEASE_TIMEOUT_SECONDS", 0.01)
    seen: list[dict] = []
    asyncio.get_running_loop().set_exception_handler(lambda _, ctx: seen.append(ctx))
    db.delay = 0.05
    db.fail = RuntimeError("late")
    await _ledger(db).release("vm", 7)
    await asyncio.sleep(0.1)
    assert slots._background == set()
    gc.collect()
    # Its exception was retrieved: asyncio doesn't log it as never retrieved.
    assert seen == []


async def test_a_cancelled_caller_leaves_the_call_running_in_the_background():
    finish = asyncio.Event()

    async def slow():
        await finish.wait()
        raise RuntimeError("late")

    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.01):
            await slots._bounded(slow(), 10)
    [task] = slots._background
    finish.set()
    await asyncio.wait({task})
    await asyncio.sleep(0)
    assert slots._background == set()


async def test_a_cancelled_background_call_is_dropped():
    async def forever():
        await asyncio.Event().wait()

    with pytest.raises(TimeoutError):
        await slots._bounded(forever(), 0.01)
    [task] = slots._background
    task.cancel()
    await asyncio.wait({task})
    await asyncio.sleep(0)  # the done callback runs on the next turn
    assert slots._background == set()


async def test_release_writes_both_levels(db):
    db.docs["pool"] = {"holders": {"vm": _live("vm")}}
    db.docs["inst-7"] = {"holders": {"vm": _live("vm")}}
    await _ledger(db).release("vm", 7)
    assert db.docs["pool"]["holders"] == {}
    assert db.docs["pool"]["released"]["vm"]["installation_id"] == 7
    assert db.docs["inst-7"]["holders"] == {}


async def test_release_passes_owned_through(db):
    await _ledger(db).release("vm", 7)
    assert db.transactions[0].writes == []
    await _ledger(db).release("vm", 7, owned=True)
    assert db.docs["pool"]["released"]["vm"]["vcpus"] == 0


async def test_release_of_another_installations_vm_writes_nothing(db):
    db.docs["pool"] = {"holders": {"vm": _live("vm", iid=8)}}
    await _ledger(db).release("vm", 7)
    assert db.transactions[0].writes == []


async def test_release_failure_is_logged_not_raised(db, caplog):
    db.fail = RuntimeError("down")
    await _ledger(db).release("vm", 7)
    [record] = [r for r in caplog.records if r.message == "Slot release failed"]
    assert (record.vm_name, record.error_class) == ("vm", "RuntimeError")


async def test_apply_repair_writes_the_plan(db, caplog):
    old = datetime.now(UTC) - timedelta(hours=1)
    db.docs["pool"] = {"holders": {"gone": _holder("gone", at=old).to_value()}}
    db.docs["inst-7"] = {"holders": {}}
    db.docs["inst-8"] = {"holders": {}}
    db.docs["inst-x"] = {"holders": {"stray": _live("stray")}}
    with caplog.at_level(logging.INFO):
        result = await _ledger(db).apply_repair(
            [_vm("a")],
            set(),
            datetime.now(UTC),
            vcpus_of=_vcpus,
            vm_lifetime=LIFETIME,
        )
    assert (result.holders, result.dropped, result.adopted) == (1, 1, 1)
    assert set(db.docs["pool"]["holders"]) == {"a"}
    assert set(db.docs["inst-7"]["holders"]) == {"a"}
    # Holding nothing: deleted.
    assert "inst-8" not in db.docs
    # Not an installation document: left alone.
    assert set(db.docs["inst-x"]["holders"]) == {"stray"}
    [record] = [r for r in caplog.records if r.message == "Slot repair"]
    assert (record.holders, record.adopted, record.installations_changed) == (
        1,
        1,
        2,
    )


async def test_apply_repair_of_a_current_ledger_writes_nothing(db):
    await _ledger(db).apply_repair(
        [], set(), datetime.now(UTC), vcpus_of=_vcpus, vm_lifetime=LIFETIME
    )
    assert db.transactions[0].writes == []


async def test_apply_repair_failure_is_logged(db, caplog):
    db.docs["pool"] = {"version": LEDGER_VERSION + 1}
    result = await _ledger(db).apply_repair(
        [], set(), NOW, vcpus_of=_vcpus, vm_lifetime=LIFETIME
    )
    assert result is None
    [record] = [r for r in caplog.records if r.message == "Slot repair failed"]
    assert record.error_class == "NewerLedger"


async def test_apply_repair_reports_holders_per_installation(db):
    db.docs["pool"] = {"holders": {"a": _live("a"), "b": _live("b")}}
    result = await _ledger(db).apply_repair(
        [_vm("c", iid="8")],
        set(),
        datetime.now(UTC),
        vcpus_of=_vcpus,
        vm_lifetime=LIFETIME,
    )
    assert result.by_installation == {7: 2, 8: 1}


def _live_waiter(seen_minutes_ago: int = 1) -> dict:
    now = datetime.now(UTC)
    return _waiter(
        queued_at=now - timedelta(hours=1),
        seen_at=now - timedelta(minutes=seen_minutes_ago),
    ).to_value()


async def test_release_and_repair_keep_waiters(db):
    """Both rewrite the pool's whole document."""
    waiters = {"w": _live_waiter()}
    db.docs["pool"] = {"holders": {"vm": _live("vm")}, "waiters": waiters}
    await _ledger(db).release("vm", 7)
    assert db.docs["pool"]["holders"] == {}
    assert db.docs["pool"]["waiters"] == waiters
    await _ledger(db).apply_repair(
        [_vm("a")], set(), datetime.now(UTC), vcpus_of=_vcpus, vm_lifetime=LIFETIME
    )
    assert set(db.docs["pool"]["holders"]) == {"a"}
    assert db.docs["pool"]["waiters"] == waiters


async def test_sync_waiters_refreshes_adds_keeps_recent_and_drops(db):
    recent = _live_waiter(0)
    since = datetime.now(UTC) - timedelta(minutes=2)
    # `_live` holders carry a time: one from before `since`, one after.
    earlier = {**_live("a"), "job_key": "displaced", "at": since - timedelta(hours=1)}
    started = {**_live("b"), "job_key": "started", "at": since + timedelta(minutes=1)}
    poison = {"job_key": "poison"}
    db.docs["pool"] = {
        "holders": {"a": earlier, "b": started, "c": poison},
        "waiters": {
            "waiting": _live_waiter(6),
            "recent": recent,
            "gone": _live_waiter(6),
            "poison": "x",
        },
    }
    queued_at = db.docs["pool"]["waiters"]["waiting"]["queued_at"]
    place = _waiter(2, iid=7)
    await _ledger(db).sync_waiters(
        {key: place for key in ("waiting", "lost", "displaced", "started")}, since
    )
    pool = db.docs["pool"]
    # Its earlier VM holds a slot under `displaced`, but another job has it.
    # `started` got its own after it was read as waiting.
    assert set(pool["waiters"]) == {"waiting", "recent", "lost", "displaced"}
    assert pool["waiters"]["waiting"]["seen_at"] > since
    assert pool["waiters"]["waiting"]["queued_at"] == queued_at
    lost = pool["waiters"]["lost"]
    assert (lost["installation_id"], lost["vcpus"]) == (7, 2)
    assert lost["queued_at"] == place.queued_at and lost["seen_at"] > since
    assert pool["waiters"]["recent"] == recent
    assert pool["holders"] == {"a": earlier, "b": started, "c": poison}
    # Nothing to refresh or drop: no write.
    await _ledger(db).sync_waiters({}, since)
    assert db.transactions[-1].writes == []


async def test_sync_waiters_failure_is_logged(db, caplog):
    db.fail = RuntimeError("down")
    await _ledger(db).sync_waiters({}, NOW)
    [record] = [r for r in caplog.records if r.message == "Slot waiters sync failed"]
    assert record.error_class == "RuntimeError"


async def test_noop_ledger():
    ledger = NoopSlotLedger()
    assert not ledger.enabled
    assert (await ledger.acquire(_live_req(), NO_CAPS, DEFER)).outcome == "skipped"
    assert await ledger.release("vm", 7) is None
    assert await ledger.sync_waiters({}, NOW) is None
    assert (
        await ledger.apply_repair([], set(), NOW, vcpus_of=_vcpus, vm_lifetime=LIFETIME)
        is None
    )


def test_init_slot_ledger(monkeypatch):
    monkeypatch.setattr(slots, "_ledger", NoopSlotLedger())
    client = object()
    slots.init_slot_ledger(client)  # type: ignore[arg-type]
    assert isinstance(slots.get_slot_ledger(), FirestoreSlotLedger)
    slots.init_slot_ledger(None)
    assert isinstance(slots.get_slot_ledger(), NoopSlotLedger)
