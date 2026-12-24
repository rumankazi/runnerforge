"""Slot ledger (ADR-020 step 5).

Which runner VMs hold a slot, kept in Firestore so every Cloud Run instance
sees the same count. Two levels, so a tenant's burst contends on its own
document and only requests within its limit reach the shared one:

- `capacity/inst-<id>`: one installation's holders, for its
  `max_concurrent_vms` limit;
- `capacity/pool`: every holder, for the global caps, plus `released`: VMs
  released lately. The pool keeps counting a released VM for RELEASE_HOLD
  (its delete takes a while to free quota), and repair never adopts a name
  released just before or after its listing. With the caps on it also holds
  `waiters`: jobs the full pool turned away, whose place in the queue a new
  webhook may not take.

Holders are keyed by VM name, so a retried or redelivered acquire is
idempotent. Most VM ends send no signal (runtime cap, Spot preemption, a guest
powering off, a lost webhook), so slots are released by repairing the ledger
against the reconciler's GCE listing, not by events alone.

Decisions are enforced: a VM is made only for a request that got a slot. One
transaction decides, and also writes what follows from the answer: the
webhook's deferral here, a reconciler start's claim in job_store. Every
transaction takes its documents in one order (installation, pool, job).
Callers decide what an unanswered request means (handlers.slots_fail_open).

Like the registry, this module doesn't import config: caps come in as
parameters. Every Firestore call is bounded (`_bounded`) and never raises.
"""

import asyncio
import logging
import random
import re
import time
from collections.abc import Awaitable, Callable, Coroutine, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol

from google.api_core.exceptions import Aborted
from google.cloud import firestore

from runnerforge.models import VmInfo

logger = logging.getLogger(__name__)

CAPACITY_COLLECTION = "capacity"
POOL_DOC = "pool"
# Bumped on an incompatible change: an older version then leaves the
# ledger alone instead of rewriting it.
LEDGER_VERSION = 1
# A holder whose VM isn't listed is dropped once it is older than this: an
# insert takes up to a minute to show in a listing (reconcile.START_GRACE).
LEASE_GRACE = timedelta(minutes=3)
# Added to a VM's runtime cap for a holder's expiry, so a VM GCE deleted at
# its cap frees its slot even while the reconciler is down.
EXPIRY_SLACK = timedelta(minutes=15)
# An adopted holder's earliest expiry, so a VM near its cap isn't adopted,
# expired and adopted again every run.
ADOPTED_MIN_TTL = timedelta(minutes=8)
# How long the pool still counts a released VM unless a listing shows it gone.
RELEASE_HOLD = timedelta(minutes=2)
# How long a released name is remembered at all.
TOMBSTONE_TTL = timedelta(minutes=15)
# vCPUs counted for a machine type nobody can size: the largest size.
UNKNOWN_VCPUS = 16
# A VM in these statuses is being stopped or deleted: kept while held, never
# adopted.
STOPPING_STATUSES = frozenset({"STOPPING", "PENDING_STOP"})

# Hard bounds. A transaction's rollback runs on gapic defaults (up to 60 s),
# so a call that times out is left to finish in the background (`_bounded`).
ACQUIRE_TIMEOUT_SECONDS = 3.0
RELEASE_TIMEOUT_SECONDS = 2.0
REPAIR_TIMEOUT_SECONDS = 10.0
# Attempts at a contended transaction; the bounds above still end the call.
MAX_ATTEMPTS = 5
# A retry waits a random time up to this, so transactions that collided don't
# collide again.
RETRY_JITTER_SECONDS = 0.1
# A waiter nobody has seen for this long (its job was cancelled, or the
# reconciler is down) stops holding room in the pool. The capacity pass, every
# 5 minutes, refreshes the ones still waiting.
WAITER_TTL = timedelta(minutes=15)

Outcome = Literal[
    "granted",  # this call added the holder
    "held",  # the VM already holds a slot (a redelivery or a retry)
    "installation_full",
    "pool_full",
    "moved_on",  # the job started, ended, or the reconciler already took it
    "unavailable",  # the ledger couldn't answer in time
    "skipped",  # no ledger (JOB_STORE=none) or not asked
]
Source = Literal["webhook", "reconcile", "adopted"]

_SUFFIX_VCPUS = re.compile(r"-(\d+)$")


def machine_vcpus(machine_type: str, known: int | None) -> int:
    """vCPUs a VM of this type counts for: `known` (the machine-types
    cache), else the number ending its name (n2-standard-4), else the
    largest size, which over-counts on purpose."""
    if known is not None:
        return known
    match = _SUFFIX_VCPUS.search(machine_type)
    return int(match.group(1)) if match else UNKNOWN_VCPUS


def installation_doc(installation_id: int) -> str:
    return f"inst-{installation_id}"


# `Holder.raw` of a holder that parsed.
PARSED: Any = object()


@dataclass(frozen=True, slots=True)
class Holder:
    vm_name: str
    # None for a VM whose label doesn't say, or a holder that didn't parse.
    installation_id: int | None
    job_key: str | None
    vcpus: int
    source: str
    at: datetime | None
    expires_at: datetime | None
    # What a holder that didn't parse was stored as, written back unchanged:
    # a newer version's holder stays intact, and still counts here.
    raw: Any = PARSED

    @property
    def parsed(self) -> bool:
        return self.raw is PARSED

    def expired(self, now: datetime) -> bool:
        return self.expires_at is not None and self.expires_at <= now

    def to_value(self) -> Any:
        if not self.parsed:
            return self.raw
        return {
            "installation_id": self.installation_id,
            "job_key": self.job_key,
            "vcpus": self.vcpus,
            "source": self.source,
            "at": self.at,
            "expires_at": self.expires_at,
        }


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def holder_from_value(vm_name: str, value: Any) -> Holder:
    """Parse one stored holder. One that doesn't parse still counts as one
    VM of the largest size, so a bad write can only over-count."""
    data = value if isinstance(value, dict) else {}
    installation_id = _int(data.get("installation_id"))
    vcpus = _int(data.get("vcpus"))
    at, expires_at = data.get("at"), data.get("expires_at")
    job_key = data.get("job_key")
    if (
        "installation_id" not in data
        or (installation_id is None and data["installation_id"] is not None)
        or vcpus is None
        or vcpus < 0
        or not isinstance(at, datetime)
        or not isinstance(expires_at, datetime)
        or not (job_key is None or isinstance(job_key, str))
    ):
        return Holder(vm_name, None, None, UNKNOWN_VCPUS, "unknown", None, None, value)
    return Holder(
        vm_name,
        installation_id,
        job_key,
        vcpus,
        str(data.get("source") or "unknown"),
        at,
        expires_at,
    )


@dataclass(frozen=True, slots=True)
class Released:
    installation_id: int | None
    vcpus: int
    released_at: datetime
    # A listing no longer shows the VM: it stops counting.
    gone: bool = False

    def counts(self, now: datetime) -> bool:
        return not self.gone and now - self.released_at < RELEASE_HOLD

    def to_value(self) -> dict[str, Any]:
        return {
            "installation_id": self.installation_id,
            "vcpus": self.vcpus,
            "released_at": self.released_at,
            "gone": self.gone,
        }


def released_from_value(value: Any) -> Released | None:
    """A tombstone that doesn't parse is dropped: at worst a VM being
    deleted is adopted for one run."""
    data = value if isinstance(value, dict) else {}
    released_at = data.get("released_at")
    if not isinstance(released_at, datetime):
        return None
    return Released(
        _int(data.get("installation_id")),
        max(_int(data.get("vcpus")) or 0, 0),
        released_at,
        data.get("gone") is True,
    )


@dataclass(frozen=True, slots=True)
class Caps:
    """The global caps; 0 is off."""

    max_total_vms: int = 0
    max_total_vcpus: int = 0

    @property
    def enabled(self) -> bool:
        return self.max_total_vms > 0 or self.max_total_vcpus > 0

    def too_big(self, vcpus: int) -> bool:
        """Bigger than the whole vCPU cap: it would never fit, and would
        hold up every job behind it."""
        return 0 < self.max_total_vcpus < vcpus


NO_CAPS = Caps()


@dataclass(frozen=True, slots=True)
class SlotRequest:
    vm_name: str
    installation_id: int
    job_key: str
    vcpus: int
    # The installation's `max_concurrent_vms`; None is unlimited.
    per_installation: int | None
    expires_at: datetime
    source: Literal["webhook", "reconcile"]
    # The job's place in the queue if the pool is full.
    queued_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Waiter:
    """A job the full pool turned away, keyed by its job key."""

    installation_id: int | None
    vcpus: int
    queued_at: datetime
    seen_at: datetime

    def to_value(self) -> dict[str, Any]:
        return {
            "installation_id": self.installation_id,
            "vcpus": self.vcpus,
            "queued_at": self.queued_at,
            "seen_at": self.seen_at,
        }


def waiter_from_value(value: Any) -> Waiter | None:
    """A waiter that doesn't parse is dropped: its job only loses its place."""
    data = value if isinstance(value, dict) else {}
    vcpus = _int(data.get("vcpus"))
    queued_at, seen_at = data.get("queued_at"), data.get("seen_at")
    if (
        vcpus is None
        or vcpus < 0
        or not isinstance(queued_at, datetime)
        or not isinstance(seen_at, datetime)
    ):
        return None
    return Waiter(_int(data.get("installation_id")), vcpus, queued_at, seen_at)


@dataclass(frozen=True, slots=True)
class Decision:
    outcome: Outcome
    holders: dict[str, Holder]
    released: dict[str, Released]
    changed: bool
    waiters: dict[str, Waiter] = field(default_factory=dict)


def _counted(
    holders: Mapping[str, Holder], released: Mapping[str, Released], now: datetime
) -> tuple[int, int]:
    counting = [r for r in released.values() if r.counts(now)]
    return (
        len(holders) + len(counting),
        sum(h.vcpus for h in holders.values()) + sum(r.vcpus for r in counting),
    )


def decide(
    holders: Mapping[str, Holder],
    req: SlotRequest,
    now: datetime,
    *,
    limit: int | None = None,
    caps: Caps = NO_CAPS,
    released: Mapping[str, Released] | None = None,
    waiters: Mapping[str, Waiter] | None = None,
) -> Decision:
    """One level's answer to an acquire. Expired holders, old tombstones and
    stale waiters are dropped first; `changed` says whether the document
    needs a write."""
    old_released = dict(released or {})
    old_waiters = dict(waiters or {})
    live = {n: h for n, h in holders.items() if not h.expired(now)}
    kept = {
        n: r for n, r in old_released.items() if now - r.released_at < TOMBSTONE_TTL
    }
    waiting = {k: w for k, w in old_waiters.items() if now - w.seen_at < WAITER_TTL}
    # Out of the way for the count below, and gone for good on a grant.
    own = waiting.pop(req.job_key, None)
    changed = (
        len(live) != len(holders)
        or len(kept) != len(old_released)
        or len(waiting) != len(old_waiters)
    )
    if req.vm_name in live:
        return Decision("held", live, kept, changed, waiting)
    if limit is not None and len(live) >= limit:
        return Decision("installation_full", live, kept, changed, waiting)
    vms, vcpus = _counted(live, kept, now)
    if req.source == "webhook":
        # Room is kept for jobs already waiting. The capacity pass doesn't
        # count them: it serves them itself, oldest first.
        vms += len(waiting)
        vcpus += sum(w.vcpus for w in waiting.values())
    if (caps.max_total_vms and vms >= caps.max_total_vms) or (
        caps.max_total_vcpus and vcpus + req.vcpus > caps.max_total_vcpus
    ):
        queued_at = own.queued_at if own is not None else req.queued_at or now
        waiting[req.job_key] = Waiter(req.installation_id, req.vcpus, queued_at, now)
        return Decision("pool_full", live, kept, True, waiting)
    # Held again: a capacity refund reuses the name of a VM GCE never made.
    kept.pop(req.vm_name, None)
    live[req.vm_name] = Holder(
        req.vm_name,
        req.installation_id,
        req.job_key,
        req.vcpus,
        req.source,
        now,
        req.expires_at,
    )
    return Decision("granted", live, kept, True, waiting)


@dataclass
class Ledger:
    """The ledger as one transaction read it."""

    pool: dict[str, Holder] = field(default_factory=dict)
    released: dict[str, Released] = field(default_factory=dict)
    installations: dict[int, dict[str, Holder]] = field(default_factory=dict)
    # Not touched by `release` and `repair`, only carried through: they
    # rewrite the pool's whole document.
    waiters: dict[str, Waiter] = field(default_factory=dict)


@dataclass
class RepairPlan:
    ledger: Ledger
    # Installations whose document changed, and whether the pool did.
    installations_changed: set[int]
    pool_changed: bool
    dropped: int = 0
    adopted: int = 0
    # Installation documents left holding nothing: deleted, so an
    # uninstalled installation's ID isn't kept.
    installations_emptied: set[int] = field(default_factory=set)


def release(
    ledger: Ledger,
    vm_name: str,
    installation_id: int,
    now: datetime,
    *,
    owned: bool = False,
) -> tuple[bool, bool]:
    """Release one VM in place: its installation counts it no longer, the
    pool for RELEASE_HOLD more, and the name becomes a tombstone repair
    won't adopt. A pool holder of another installation is left alone: a
    runner's name is chosen by whoever registered it. A name nobody holds
    gets a tombstone only if `owned` (the caller checked the VM's labels):
    otherwise anyone could add VMs to the pool's count. Returns whether the
    installation's document and the pool changed."""
    inst = ledger.installations.get(installation_id, {})
    inst_changed = inst.pop(vm_name, None) is not None
    holder = ledger.pool.get(vm_name)
    if holder is not None and holder.installation_id not in (installation_id, None):
        return inst_changed, False
    if holder is None and (vm_name in ledger.released or not owned):
        return inst_changed, False
    ledger.pool.pop(vm_name, None)
    ledger.released[vm_name] = Released(
        installation_id, holder.vcpus if holder else 0, now
    )
    return inst_changed, True


def repair(
    ledger: Ledger,
    vms: Iterable[VmInfo],
    deleted: set[str],
    listed_at: datetime,
    now: datetime,
    *,
    vcpus_of: Callable[[str], int],
    vm_lifetime: timedelta,
) -> RepairPlan:
    """Bring the ledger in line with a GCE listing taken at `listed_at`:
    drop holders of VMs that are gone or that this run deleted, and adopt
    listed VMs nobody holds (made by an older revision, or whose acquire
    failed)."""
    listed = {vm.name: vm for vm in vms if vm.name not in deleted}
    stale = listed_at - LEASE_GRACE
    released = {
        n: r for n, r in ledger.released.items() if now - r.released_at < TOMBSTONE_TTL
    }
    pool_changed = len(released) != len(ledger.released)
    for name, r in list(released.items()):
        # Only a listing taken after the release can say the VM is gone, and
        # not of a VM this run deleted (left out of `listed`, but listed).
        if (
            name not in listed
            and name not in deleted
            and not r.gone
            and r.released_at <= listed_at
        ):
            released[name] = replace(r, gone=True)
            pool_changed = True

    pool: dict[str, Holder] = {}
    dropped = 0
    for name, holder in ledger.pool.items():
        if name in deleted:
            released[name] = Released(holder.installation_id, holder.vcpus, now)
            dropped += 1
        elif name in listed or (holder.at is not None and holder.at >= stale):
            pool[name] = holder
        else:
            dropped += 1
    for name in deleted - set(ledger.pool):
        if name not in released:
            # Unheld (an older revision's VM): still never adopted while its
            # delete runs.
            released[name] = Released(None, 0, now)
            pool_changed = True
    pool_changed = pool_changed or dropped > 0

    adopted = 0
    for name, vm in listed.items():
        current = pool.get(name)
        if current is not None and current.parsed:
            continue
        if vm.status in STOPPING_STATUSES:
            continue
        tomb = released.get(name)
        if tomb is not None and tomb.released_at > listed_at - RELEASE_HOLD:
            # Released after (or just before) the listing: being deleted.
            continue
        released.pop(name, None)
        pool[name] = _adopt(vm, now, vcpus_of, vm_lifetime)
        adopted += 1
        pool_changed = True

    installations: dict[int, dict[str, Holder]] = {}
    changed: set[int] = set()
    emptied: set[int] = set()
    iids = set(ledger.installations) | {
        h.installation_id for h in pool.values() if h.installation_id is not None
    }
    for iid in iids:
        old = ledger.installations.get(iid, {})
        new = {n: h for n, h in pool.items() if h.installation_id == iid}
        # A grant whose pool step hasn't landed yet (or failed): kept until
        # its lease runs out, like an unlisted pool holder.
        for name, holder in old.items():
            if (
                name not in new
                and name not in deleted
                and name not in released
                and holder.at is not None
                and holder.at >= stale
            ):
                new[name] = holder
        if not new:
            # Only a document that exists is in the old ledger.
            emptied.add(iid)
            continue
        installations[iid] = new
        if new != old:
            changed.add(iid)
    return RepairPlan(
        Ledger(pool, released, installations, ledger.waiters),
        changed,
        pool_changed,
        dropped,
        adopted,
        emptied,
    )


def _adopt(
    vm: VmInfo, now: datetime, vcpus_of: Callable[[str], int], vm_lifetime: timedelta
) -> Holder:
    labels = vm.labels
    iid = int(labels.installation_id) if labels.installation_id.isdigit() else None
    key = (
        f"{labels.run_id}-{labels.job_id}-{labels.run_attempt}"
        if labels.run_id and labels.job_id and labels.run_attempt
        else None
    )
    return Holder(
        vm.name,
        iid,
        key,
        vcpus_of(vm.machine_type),
        "adopted",
        now,
        max(vm.creation_timestamp + vm_lifetime + EXPIRY_SLACK, now + ADOPTED_MIN_TTL),
    )


@dataclass(frozen=True, slots=True)
class SlotResult:
    outcome: Outcome
    # Counts as the deciding level saw them; None if it didn't answer.
    holders: int | None = None
    installation_holders: int | None = None
    vcpus_held: int | None = None
    error_class: str | None = None


@dataclass(frozen=True, slots=True)
class Deferral:
    """The job's record of a webhook that found no free slot, written in the
    transaction that decided it: a deferral nobody recorded would be a lost
    job. The caller names the collection, since job_store imports this
    module."""

    collection: str
    key: str
    base: dict[str, Any]
    decision: dict[str, Any]

    def fields(self, result: SlotResult, now: datetime) -> dict[str, Any]:
        """What to merge into the record, as `record_fact` would write it."""
        why: dict[str, Any] = {"reason": "pool_full"}
        if result.outcome == "installation_full":
            why = {
                "reason": "limit_concurrency",
                "active_vms": result.installation_holders,
            }
        # The pool's counts stay out: tenants see their records, and those
        # would show other tenants' use.
        return {
            **self.base,
            "open": True,
            "decision": {**self.decision, **why, "at": now, "source": "webhook"},
        }


@dataclass(frozen=True, slots=True)
class RepairResult:
    holders: int
    dropped: int
    adopted: int
    # Holders per installation after the repair: what its limit counts.
    by_installation: dict[int, int] = field(default_factory=dict)


class SlotLedger(Protocol):
    enabled: bool

    async def acquire(
        self,
        req: SlotRequest,
        caps: Caps,
        defer: Deferral,
        timeout: float = ACQUIRE_TIMEOUT_SECONDS,
    ) -> SlotResult:
        """Take a slot for `req.vm_name`, or record `defer` if there is none
        free. Never raises."""
        ...

    async def release(
        self, vm_name: str, installation_id: int, *, owned: bool = False
    ) -> None:
        """Release a VM's slot, best effort: repair catches a miss. `owned`:
        the caller checked the VM is this installation's (see `release`)."""
        ...

    async def apply_repair(
        self,
        vms: list[VmInfo],
        deleted: set[str],
        listed_at: datetime,
        *,
        vcpus_of: Callable[[str], int],
        vm_lifetime: timedelta,
    ) -> RepairResult | None:
        """Repair the ledger against a listing; None if it failed."""
        ...

    async def sync_waiters(self, keep: Mapping[str, Waiter], since: datetime) -> None:
        """Make the waiters `keep` plus those seen since `since` (when the
        caller began reading who waits), best effort. One already there keeps
        its `queued_at`."""
        ...


class NoopSlotLedger:
    """`JOB_STORE=none`: no Firestore, so no ledger."""

    enabled = False

    async def acquire(
        self,
        req: SlotRequest,
        caps: Caps,
        defer: Deferral,
        timeout: float = ACQUIRE_TIMEOUT_SECONDS,
    ) -> SlotResult:
        return SlotResult("skipped")

    async def release(
        self, vm_name: str, installation_id: int, *, owned: bool = False
    ) -> None:
        return None

    async def apply_repair(
        self,
        vms: list[VmInfo],
        deleted: set[str],
        listed_at: datetime,
        *,
        vcpus_of: Callable[[str], int],
        vm_lifetime: timedelta,
    ) -> RepairResult | None:
        return None

    async def sync_waiters(self, keep: Mapping[str, Waiter], since: datetime) -> None:
        return None


class NewerLedger(Exception):
    """The ledger was written by a newer version: leave it alone."""


# Calls that outlived their bound, kept referenced until they finish.
_background: set[asyncio.Task[Any]] = set()


def _finished(task: asyncio.Task[Any]) -> None:
    _background.discard(task)
    if not task.cancelled():
        # Retrieved so asyncio doesn't log "exception never retrieved"; the
        # caller already reported this call as failed.
        task.exception()


async def _bounded[T](coro: Coroutine[Any, Any, T], timeout: float) -> T:
    """Await `coro` for at most `timeout` seconds. Unlike asyncio.timeout,
    the wait doesn't include the rollback a cancelled transaction runs: a
    call past its bound keeps running in the background, and may still
    commit unless `transact` was told to abandon it."""
    task = asyncio.ensure_future(coro)
    try:
        done, _ = await asyncio.wait({task}, timeout=timeout)
    except BaseException:
        # The caller was cancelled: the call carries on alone, like a timeout.
        _keep(task)
        raise
    if task in done:
        return task.result()
    _keep(task)
    raise TimeoutError


def _keep(task: asyncio.Task[Any]) -> None:
    _background.add(task)
    task.add_done_callback(_finished)


async def transact[T](
    client: firestore.AsyncClient,
    fn: Callable[..., Awaitable[T]],
    timeout: float,
    *args: Any,
    abandon_late: bool = False,
) -> T:
    """Run `fn(transaction, *args)` in a transaction, bounded. A release or a
    repair past its bound may still land. With `abandon_late` the transaction
    rolls back instead of committing once its caller gave up: the caller has
    acted on "no answer" by then. Only a commit already on its way at the
    bound can still land: a slot or a claim taken that way has no VM, and
    repair and the reconciler's restart clean it up."""
    gave_up = False
    attempts = 0

    async def step(transaction) -> T:
        nonlocal attempts
        attempts += 1
        if attempts > 1:
            await asyncio.sleep(random.uniform(0, RETRY_JITTER_SECONDS))
        result = await fn(transaction, *args)
        if gave_up and abandon_late:
            raise TimeoutError
        return result

    async def run() -> T:
        # The client retries ABORTED only from a commit. A read gets it too,
        # when it waits too long for another transaction's lock.
        while True:
            try:
                return await firestore.async_transactional(step)(
                    client.transaction(max_attempts=MAX_ATTEMPTS)
                )
            except Aborted:
                if gave_up or attempts >= MAX_ATTEMPTS:
                    raise

    try:
        return await _bounded(run(), timeout)
    except BaseException:
        gave_up = True
        raise


def _holders(data: dict[str, Any]) -> dict[str, Holder]:
    raw = data.get("holders")
    if not isinstance(raw, dict):
        return {}
    return {str(n): holder_from_value(str(n), v) for n, v in raw.items()}


def _released(data: dict[str, Any]) -> dict[str, Released]:
    raw = data.get("released")
    if not isinstance(raw, dict):
        return {}
    parsed = {str(n): released_from_value(v) for n, v in raw.items()}
    return {n: r for n, r in parsed.items() if r is not None}


def _waiters(data: dict[str, Any]) -> dict[str, Waiter]:
    raw = data.get("waiters")
    if not isinstance(raw, dict):
        return {}
    parsed = {str(k): waiter_from_value(v) for k, v in raw.items()}
    return {k: w for k, w in parsed.items() if w is not None}


def _check_version(data: dict[str, Any]) -> None:
    version = data.get("version")
    if isinstance(version, int) and version > LEDGER_VERSION:
        raise NewerLedger


def _pool_value(
    holders: Mapping[str, Holder],
    released: Mapping[str, Released],
    waiters: Mapping[str, Waiter],
    now: datetime,
) -> dict[str, Any]:
    return {
        "version": LEDGER_VERSION,
        "holders": {n: h.to_value() for n, h in holders.items()},
        "released": {n: r.to_value() for n, r in released.items()},
        "waiters": {k: w.to_value() for k, w in waiters.items()},
        "updated_at": now,
    }


def _installation_value(
    installation_id: int, holders: Mapping[str, Holder], now: datetime
) -> dict[str, Any]:
    return {
        "version": LEDGER_VERSION,
        "installation_id": installation_id,
        "holders": {n: h.to_value() for n, h in holders.items()},
        "updated_at": now,
    }


def _ref(client: firestore.AsyncClient, doc_id: str):
    return client.collection(CAPACITY_COLLECTION).document(doc_id)


@dataclass(frozen=True, slots=True)
class SlotStep:
    """An acquire inside a transaction: the answer, and the `capacity`
    documents to write for it."""

    result: SlotResult
    writes: tuple[tuple[str, dict[str, Any]], ...] = ()


async def read_slot(
    transaction,
    client: firestore.AsyncClient,
    req: SlotRequest,
    caps: Caps,
    now: datetime,
) -> SlotStep:
    """Decide an acquire. Only reads, so the caller can read more before
    `write_slot`. An installation at its limit never touches the pool, and a
    full pool leaves the installation's document as it was."""
    writes: list[tuple[str, dict[str, Any]]] = []
    inst: Decision | None = None
    inst_holders: int | None = None
    # An unlimited installation has no limit to check; repair keeps its
    # document current for when it gets one.
    if req.per_installation is not None:
        doc_id = installation_doc(req.installation_id)
        snapshot = await _ref(client, doc_id).get(transaction=transaction)
        data = snapshot.to_dict() or {}
        _check_version(data)
        inst = decide(_holders(data), req, now, limit=req.per_installation)
        inst_holders = len(inst.holders)
        if inst.changed:
            value = _installation_value(req.installation_id, inst.holders, now)
            writes.append((doc_id, value))
        if inst.outcome == "installation_full":
            return SlotStep(
                SlotResult(inst.outcome, installation_holders=inst_holders),
                tuple(writes),
            )
    snapshot = await _ref(client, POOL_DOC).get(transaction=transaction)
    data = snapshot.to_dict() or {}
    _check_version(data)
    pool = decide(
        _holders(data),
        req,
        now,
        caps=caps,
        released=_released(data),
        waiters=_waiters(data),
    )
    outcome = pool.outcome
    if outcome == "pool_full":
        writes.clear()
    elif inst is not None and inst.outcome == "held":
        # `granted` only if neither level held the VM, so a release on a
        # later failure never frees another call's slot.
        outcome = "held"
    if pool.changed:
        value = _pool_value(pool.holders, pool.released, pool.waiters, now)
        writes.append((POOL_DOC, value))
    vms, vcpus = _counted(pool.holders, pool.released, now)
    return SlotStep(
        SlotResult(
            outcome, holders=vms, installation_holders=inst_holders, vcpus_held=vcpus
        ),
        tuple(writes),
    )


def write_slot(transaction, client: firestore.AsyncClient, step: SlotStep) -> None:
    for doc_id, value in step.writes:
        transaction.set(_ref(client, doc_id), value)


def log_decision(req: SlotRequest, result: SlotResult, started: float) -> None:
    logger.log(
        logging.WARNING if result.outcome == "unavailable" else logging.INFO,
        "Slot decision",
        extra={
            "outcome": result.outcome,
            "source": req.source,
            "installation_id": req.installation_id,
            "vm_name": req.vm_name,
            "vcpus": req.vcpus,
            "holders": result.holders,
            "installation_holders": result.installation_holders,
            "vcpus_held": result.vcpus_held,
            "duration_ms": round((time.monotonic() - started) * 1000),
            "error_class": result.error_class,
        },
    )


def _moved_on(rec: dict[str, Any]) -> bool:
    """A deferral must not overwrite this record: the job runs or is done,
    or a reconciler start already made its VM."""
    decision = rec.get("decision")
    return (
        isinstance(rec.get("completed"), dict)
        or isinstance(rec.get("in_progress"), dict)
        or rec.get("open") is False
        or (isinstance(decision, dict) and int(decision.get("start") or 0) >= 1)
    )


class FirestoreSlotLedger:
    # Every call catches Exception on purpose, like the job store: a ledger
    # outage must not fail a webhook. Each failure is logged by class only.

    enabled = True

    def __init__(self, client: firestore.AsyncClient):
        self._client = client
        # One acquire at a time per document in this process. Transactions
        # that read the same document at once block each other's commits.
        self._gates: dict[str, asyncio.Lock] = {}

    def _gate(self, doc_id: str) -> asyncio.Lock:
        return self._gates.setdefault(doc_id, asyncio.Lock())

    def _ref(self, doc_id: str):
        return _ref(self._client, doc_id)

    async def acquire(
        self,
        req: SlotRequest,
        caps: Caps,
        defer: Deferral,
        timeout: float = ACQUIRE_TIMEOUT_SECONDS,
    ) -> SlotResult:
        started = time.monotonic()
        try:
            # Bounds the wait for a turn too.
            async with asyncio.timeout(timeout):
                result = await self._acquire(req, caps, defer, timeout)
        except Exception as exc:  # noqa: BLE001
            result = SlotResult("unavailable", error_class=type(exc).__name__)
        log_decision(req, result, started)
        return result

    async def _acquire(
        self, req: SlotRequest, caps: Caps, defer: Deferral, timeout: float
    ) -> SlotResult:
        async def decide_slot() -> SlotResult:
            async with self._gate(POOL_DOC):
                return await transact(
                    self._client,
                    self._acquire_step,
                    timeout,
                    req,
                    caps,
                    defer,
                    abandon_late=True,
                )

        if req.per_installation is None:
            return await decide_slot()
        async with self._gate(installation_doc(req.installation_id)):
            full = await self._installation_full(req)
            if full is None:
                return await decide_slot()
        # Only the job's own record left to write: no need to hold up others.
        return await transact(
            self._client, self._defer_step, timeout, full, defer, abandon_late=True
        )

    async def _installation_full(self, req: SlotRequest) -> SlotStep | None:
        """The answer for an installation at its limit, from a plain read: a
        burst past the limit then takes no lock on the document its own
        grants need. None if the transaction has to decide, or has expired
        holders to drop."""
        snapshot = await self._ref(installation_doc(req.installation_id)).get()
        data = snapshot.to_dict() or {}
        _check_version(data)
        inst = decide(
            _holders(data), req, datetime.now(UTC), limit=req.per_installation
        )
        if inst.outcome != "installation_full" or inst.changed:
            return None
        return SlotStep(
            SlotResult(inst.outcome, installation_holders=len(inst.holders))
        )

    async def _acquire_step(
        self, transaction, req: SlotRequest, caps: Caps, defer: Deferral
    ) -> SlotResult:
        now = datetime.now(UTC)
        step = await read_slot(transaction, self._client, req, caps, now)
        if step.result.outcome not in ("installation_full", "pool_full"):
            write_slot(transaction, self._client, step)
            return step.result
        return await self._defer_step(transaction, step, defer)

    async def _defer_step(
        self, transaction, step: SlotStep, defer: Deferral
    ) -> SlotResult:
        job_ref = self._client.collection(defer.collection).document(defer.key)
        snapshot = await job_ref.get(transaction=transaction)
        if _moved_on(snapshot.to_dict() or {}):
            return replace(step.result, outcome="moved_on")
        write_slot(transaction, self._client, step)
        # Merged: creates the record if the webhook's own create failed.
        transaction.set(
            job_ref, defer.fields(step.result, datetime.now(UTC)), merge=True
        )
        return step.result

    async def release(
        self, vm_name: str, installation_id: int, *, owned: bool = False
    ) -> None:
        try:
            await transact(
                self._client,
                self._release_step,
                RELEASE_TIMEOUT_SECONDS,
                vm_name,
                installation_id,
                owned,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Slot release failed",
                extra={
                    "vm_name": vm_name,
                    "installation_id": installation_id,
                    "error_class": type(exc).__name__,
                },
            )

    async def _release_step(
        self, transaction, vm_name: str, installation_id: int, owned: bool
    ) -> None:
        now = datetime.now(UTC)
        inst_ref = self._ref(installation_doc(installation_id))
        pool_ref = self._ref(POOL_DOC)
        inst_data = (await inst_ref.get(transaction=transaction)).to_dict() or {}
        pool_data = (await pool_ref.get(transaction=transaction)).to_dict() or {}
        _check_version(inst_data)
        _check_version(pool_data)
        ledger = Ledger(
            _holders(pool_data),
            _released(pool_data),
            {installation_id: _holders(inst_data)},
            _waiters(pool_data),
        )
        inst_changed, pool_changed = release(
            ledger, vm_name, installation_id, now, owned=owned
        )
        if inst_changed:
            transaction.set(
                inst_ref,
                _installation_value(
                    installation_id, ledger.installations[installation_id], now
                ),
            )
        if pool_changed:
            transaction.set(
                pool_ref,
                _pool_value(ledger.pool, ledger.released, ledger.waiters, now),
            )

    async def apply_repair(
        self,
        vms: list[VmInfo],
        deleted: set[str],
        listed_at: datetime,
        *,
        vcpus_of: Callable[[str], int],
        vm_lifetime: timedelta,
    ) -> RepairResult | None:
        started = time.monotonic()
        try:
            plan = await transact(
                self._client,
                self._repair_step,
                REPAIR_TIMEOUT_SECONDS,
                vms,
                deleted,
                listed_at,
                vcpus_of,
                vm_lifetime,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Slot repair failed", extra={"error_class": type(exc).__name__}
            )
            return None
        vms_held, vcpus_held = _counted(
            plan.ledger.pool, plan.ledger.released, datetime.now(UTC)
        )
        result = RepairResult(
            len(plan.ledger.pool),
            plan.dropped,
            plan.adopted,
            {iid: len(held) for iid, held in plan.ledger.installations.items()},
        )
        logger.info(
            "Slot repair",
            extra={
                "holders": result.holders,
                "counted_vms": vms_held,
                "vcpus_held": vcpus_held,
                "dropped": result.dropped,
                "adopted": result.adopted,
                "installations_changed": len(plan.installations_changed)
                + len(plan.installations_emptied),
                "duration_ms": round((time.monotonic() - started) * 1000),
            },
        )
        return result

    async def _repair_step(
        self,
        transaction,
        vms: list[VmInfo],
        deleted: set[str],
        listed_at: datetime,
        vcpus_of: Callable[[str], int],
        vm_lifetime: timedelta,
    ) -> RepairPlan:
        now = datetime.now(UTC)
        ledger = Ledger()
        # The whole collection: one pool document and one per installation.
        async for snap in self._client.collection(CAPACITY_COLLECTION).stream(
            transaction=transaction
        ):
            data = snap.to_dict() or {}
            _check_version(data)
            if snap.id == POOL_DOC:
                ledger.pool = _holders(data)
                ledger.released = _released(data)
                ledger.waiters = _waiters(data)
            elif snap.id.startswith("inst-") and snap.id[5:].isdigit():
                ledger.installations[int(snap.id[5:])] = _holders(data)
        plan = repair(
            ledger,
            vms,
            deleted,
            listed_at,
            now,
            vcpus_of=vcpus_of,
            vm_lifetime=vm_lifetime,
        )
        for iid in plan.installations_changed:
            transaction.set(
                self._ref(installation_doc(iid)),
                _installation_value(iid, plan.ledger.installations[iid], now),
            )
        for iid in plan.installations_emptied:
            transaction.delete(self._ref(installation_doc(iid)))
        if plan.pool_changed:
            transaction.set(
                self._ref(POOL_DOC),
                _pool_value(
                    plan.ledger.pool, plan.ledger.released, plan.ledger.waiters, now
                ),
            )
        return plan

    async def sync_waiters(self, keep: Mapping[str, Waiter], since: datetime) -> None:
        try:
            await transact(
                self._client, self._sync_step, RELEASE_TIMEOUT_SECONDS, keep, since
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Slot waiters sync failed", extra={"error_class": type(exc).__name__}
            )

    async def _sync_step(
        self, transaction, keep: Mapping[str, Waiter], since: datetime
    ) -> None:
        now = datetime.now(UTC)
        ref = self._ref(POOL_DOC)
        data = (await ref.get(transaction=transaction)).to_dict() or {}
        _check_version(data)
        holders = _holders(data)
        # Jobs that got a slot after the caller read them as waiting. Only
        # recent ones: a waiting job's earlier VM, which another job took,
        # still holds a slot under its key.
        started = {
            holder.job_key
            for holder in holders.values()
            if holder.at is not None and holder.at >= since
        }
        old = _waiters(data)
        new = {key: waiter for key, waiter in old.items() if waiter.seen_at >= since}
        for key, place in keep.items():
            if key not in started:
                new[key] = replace(old.get(key, place), seen_at=now)
        if new != old:
            transaction.set(ref, _pool_value(holders, _released(data), new, now))


_ledger: SlotLedger = NoopSlotLedger()


def init_slot_ledger(client: firestore.AsyncClient | None) -> None:
    """Use the job store's Firestore client: same database, one channel."""
    global _ledger
    _ledger = FirestoreSlotLedger(client) if client is not None else NoopSlotLedger()


def get_slot_ledger() -> SlotLedger:
    return _ledger
