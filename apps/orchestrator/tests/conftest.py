import asyncio
import copy
import os
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from google.api_core.exceptions import Aborted

FIXTURES = Path(__file__).parent / "fixtures"

_KEYS_DIR = Path(tempfile.mkdtemp(prefix="runnerforge-test-keys-"))

_private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

(_KEYS_DIR / "private_key.pem").write_bytes(
    _private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
)
(_KEYS_DIR / "public_key.pem").write_bytes(
    _private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
)

os.environ.setdefault("GITHUB_APP_PRIVATE_KEY_PATH", str(_KEYS_DIR / "private_key.pem"))
os.environ.setdefault("GITHUB_WEBHOOK_SECRET", "test-secret")
os.environ.setdefault("GITHUB_APP_ID", "12345")
os.environ.setdefault("GCP_PROJECT_ID", "test-project")
os.environ.setdefault("GCP_ZONE", "europe-west4-a")
os.environ.setdefault(
    "RUNNER_VM_SA_EMAIL", "test-runner-vm@example.iam.gserviceaccount.com"
)
os.environ.setdefault(
    "EXPECTED_SCHEDULER_SA_EMAIL", "test-scheduler@example.iam.gserviceaccount.com"
)
os.environ.setdefault("EXPECTED_AUDIENCE", "https://test-orchestrator.example")

from runnerforge import (  # noqa: E402, RUF100, this is on purpose as clients can't be initiated without the required env vars
    compute_client,
    github_client,
)


@pytest_asyncio.fixture(scope="session", autouse=True, loop_scope="session")
async def _shared_clients():
    mp = pytest.MonkeyPatch()
    mp.setattr(
        "runnerforge.compute_client.compute_v1.InstancesClient",
        lambda: MagicMock(),
    )
    mp.setattr(
        "runnerforge.compute_client.compute_v1.ZoneOperationsClient",
        lambda: MagicMock(),
    )
    mp.setattr(
        "runnerforge.compute_client.compute_v1.ImagesClient",
        lambda: MagicMock(),
    )
    await github_client.init_http_client()
    compute_client.init_compute_client()
    yield
    await github_client.close_http_client()
    compute_client.close_compute_client()


@pytest.fixture(autouse=True)
def runner_image_refresh(monkeypatch) -> AsyncMock:
    """/reconcile's image refresh, stubbed so endpoint tests don't resolve
    the shared ImagesClient mock into the image globals. Its own tests
    import it from compute_client."""
    stub = AsyncMock(return_value=None)
    monkeypatch.setattr("runnerforge.main.refresh_runner_image", stub)
    return stub


@pytest.fixture(autouse=True)
def serial_off(monkeypatch) -> AsyncMock:
    """Serial logging off (ADR-020), as the webhook and the reconciler call
    it: a stub, so their tests don't reach the shared GCE mock. Its own
    tests import it from compute_client."""
    stub = AsyncMock(return_value="submitted")
    monkeypatch.setattr("runnerforge.handlers.turn_off_serial_logging", stub)
    monkeypatch.setattr("runnerforge.reconcile.turn_off_serial_logging", stub)
    return stub


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    """Path to the tests/fixtures directory. Session-scoped — same value for the whole run."""
    return FIXTURES


@pytest.fixture(scope="session")
def rsa_keys() -> tuple[bytes, bytes]:
    """(private_key_pem, public_key_pem) bytes from the session keypair."""
    return (
        (_KEYS_DIR / "private_key.pem").read_bytes(),
        (_KEYS_DIR / "public_key.pem").read_bytes(),
    )


class FakeJobStore:
    """In-memory JobStore (ADR-018): records every call so tests assert on
    the facts a request wrote. `create_result` sets what create_if_absent
    reports."""

    enabled = True

    def __init__(self) -> None:
        from runnerforge.job_store import CreateResult

        self.create_result = CreateResult.CREATED
        # What record_fact reports: whether the write landed.
        self.record_result = True
        self.created: list[tuple[str, dict]] = []
        self.facts: list[dict] = []
        # Reconciler reads: what list_due / list_open return, and patches made.
        self.due: list[tuple[str, dict]] = []
        self.open: list[tuple[str, dict]] | None = []
        self.patches: list[tuple[str, dict]] = []
        # Capacity pass (ADR-019): open records per installation, the
        # installations queried, and the starts claimed.
        # None instead of a list: that read fails.
        self.by_installation: dict[int, list[tuple[str, dict]] | None] = {}
        self.queried: list[int] = []
        self.claims: list[tuple] = []
        # What each claim answers, in turn; past the last, "claimed".
        self.claim_results: list[str] = []
        self.slot_granted = True
        # The slot and caps each claim asked with, answered or not.
        self.slots: list[tuple] = []
        self.purged: list[tuple[int, int]] = []
        self.purge_result: int | None = 0

    async def create_if_absent(self, key, base):
        self.created.append((key, base))
        return self.create_result

    async def record_fact(self, key, base, name, fact, source="webhook", reopen=True):
        self.facts.append(
            {
                "key": key,
                "base": base,
                "name": name,
                "fact": fact,
                "source": source,
                "reopen": reopen,
            }
        )
        return self.record_result

    async def list_due(self, now, limit):
        return self.due[:limit]

    async def list_open(self, limit):
        # None: the read failed.
        return None if self.open is None else self.open[:limit]

    async def list_open_by_installation(self, installation_id, limit):
        self.queried.append(installation_id)
        recs = self.by_installation.get(installation_id, [])
        return None if recs is None else recs[:limit]

    async def claim_start(
        self, key, expected_start, decision, next_check_at, slot, caps
    ):
        from runnerforge.job_store import Claim, claimable

        self.slots.append((slot, caps))
        outcome = self.claim_results.pop(0) if self.claim_results else "claimed"
        records = {
            k: r for recs in self.by_installation.values() for k, r in recs or []
        }
        if outcome == "claimed" and not claimable(records.get(key, {}), expected_start):
            outcome = "moved_on"
        if outcome != "claimed":
            return Claim(outcome)
        self.claims.append((key, expected_start, decision, next_check_at))
        return Claim("claimed", slot is not None and self.slot_granted)

    async def patch(self, key, fields):
        self.patches.append((key, fields))

    async def delete_by_installation(self, installation_id, limit):
        # Uninstall purge (ADR-019 step 4): what it deletes, or None to fail.
        self.purged.append((installation_id, limit))
        return self.purge_result

    def names(self) -> list[str]:
        return [f["name"] for f in self.facts]

    def fact(self, name: str) -> dict:
        [found] = [f for f in self.facts if f["name"] == name]
        return found


@pytest.fixture
def fake_job_store(monkeypatch) -> FakeJobStore:
    """Swap the process-wide job store for an in-memory fake."""
    store = FakeJobStore()
    monkeypatch.setattr("runnerforge.job_store._store", store)
    return store


class FakeSlotLedger:
    """In-memory slot ledger (ADR-020 step 5): records every call; `outcome`
    sets what acquire reports, `held` what repair leaves per installation (None:
    the repair fails)."""

    enabled = True

    def __init__(self) -> None:
        self.outcome = "granted"
        self.acquired: list[tuple] = []
        self.deferrals: list = []
        self.timeouts: list[float] = []
        self.held = lambda deleted: {}
        self.synced: list[tuple] = []
        # (vm_name, installation_id, owned)
        self.released: list[tuple[str, int, bool]] = []
        self.repairs: list[dict] = []

    async def acquire(self, req, caps, defer, timeout):
        from runnerforge.slots import SlotResult

        self.acquired.append((req, caps))
        self.deferrals.append(defer)
        self.timeouts.append(timeout)
        return SlotResult(self.outcome, installation_holders=2)

    async def release(self, vm_name, installation_id, *, owned=False):
        self.released.append((vm_name, installation_id, owned))

    async def apply_repair(self, vms, deleted, listed_at, *, vcpus_of, vm_lifetime):
        from runnerforge.slots import RepairResult

        self.repairs.append(
            {
                "vms": [vm.name for vm in vms],
                "deleted": set(deleted),
                "listed_at": listed_at,
                "vcpus_of": vcpus_of,
                "vm_lifetime": vm_lifetime,
            }
        )
        if self.held is None:
            return None
        return RepairResult(len(vms), 0, 0, self.held(set(deleted)))

    async def sync_waiters(self, keep, since):
        self.synced.append((keep, since))


@pytest.fixture
def fake_slot_ledger(monkeypatch) -> FakeSlotLedger:
    """Swap the process-wide slot ledger for an in-memory fake."""
    ledger = FakeSlotLedger()
    monkeypatch.setattr("runnerforge.slots._ledger", ledger)
    return ledger


# --- Firestore transactions, in memory ---


def _merged(old: dict, new: dict) -> dict:
    """set(merge=True): nested maps merge, everything else is replaced."""
    result = dict(old)
    for key, value in new.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merged(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


class _Snap:
    def __init__(self, doc_id, data):
        self.id = doc_id
        self.exists = data is not None
        self._data = data

    def to_dict(self):
        return copy.deepcopy(self._data)


class _Doc:
    def __init__(self, db, collection, doc_id):
        self._db = db
        self.path = (collection, doc_id)
        self.id = doc_id

    async def get(self, transaction=None):
        return _Snap(self.id, await self._db.read(transaction, self.path))


class _Collection:
    def __init__(self, db, name):
        self._db = db
        self._name = name

    def document(self, doc_id):
        return _Doc(self._db, self._name, doc_id)

    async def stream(self, transaction=None):
        for doc_id in sorted(self._db.collections[self._name]):
            data = await self._db.read(transaction, (self._name, doc_id))
            yield _Snap(doc_id, data)


class _Transaction:
    def __init__(self, max_attempts):
        self.max_attempts = max_attempts
        self.attempts = 0
        self.reads: dict[tuple, int] = {}
        self.writes: list[tuple] = []

    def begin(self):
        self.attempts += 1
        self.reads = {}
        self.writes = []

    def set(self, ref, data, merge=False):
        self.writes.append(("merge" if merge else "set", ref.path, data))

    def update(self, ref, data):
        self.writes.append(("update", ref.path, data))

    def delete(self, ref):
        self.writes.append(("delete", ref.path, None))


class FakeDb:
    """A Firestore client for transactions: `docs` is the `capacity`
    collection, `jobs` the job records. A commit fails, and the transaction
    runs again, if a document it read changed meanwhile."""

    def __init__(self):
        self.docs: dict = {}
        self.jobs: dict = {}
        self.collections = {"capacity": self.docs, "jobs": self.jobs}
        self.versions: dict[tuple, int] = {}
        self.transactions: list[_Transaction] = []
        # Every document read in a transaction, in order, and outside one.
        self.read_paths: list[tuple] = []
        self.plain_reads: list[tuple] = []
        self.fail: Exception | None = None
        # How many of the next reads in a transaction lose to another's lock.
        self.aborted_reads = 0
        self.delay = 0.0

    def collection(self, name):
        return _Collection(self, name)

    def transaction(self, max_attempts):
        transaction = _Transaction(max_attempts)
        self.transactions.append(transaction)
        return transaction

    async def read(self, transaction, path):
        # Always yields, so concurrent transactions interleave.
        await asyncio.sleep(self.delay)
        if self.fail is not None:
            raise self.fail
        if transaction is None:
            self.plain_reads.append(path)
            return copy.deepcopy(self.collections[path[0]].get(path[1]))
        assert not transaction.writes, "Firestore refuses a read after a write"
        if self.aborted_reads > 0:
            self.aborted_reads -= 1
            raise Aborted("Transaction lock timeout")
        self.read_paths.append(path)
        transaction.reads[path] = self.versions.get(path, 0)
        return copy.deepcopy(self.collections[path[0]].get(path[1]))

    def commit(self, transaction) -> bool:
        if any(self.versions.get(p, 0) != v for p, v in transaction.reads.items()):
            return False
        from google.cloud import firestore

        for kind, (collection, doc_id), data in transaction.writes:
            docs = self.collections[collection]
            self.versions[collection, doc_id] = (
                self.versions.get((collection, doc_id), 0) + 1
            )
            if kind == "delete":
                docs.pop(doc_id, None)
            elif kind == "set":
                docs[doc_id] = copy.deepcopy(data)
            elif kind == "merge":
                docs[doc_id] = _merged(docs.get(doc_id, {}), data)
            else:
                updated = {**docs[doc_id], **data}
                docs[doc_id] = {
                    k: copy.deepcopy(v)
                    for k, v in updated.items()
                    if v is not firestore.DELETE_FIELD
                }
        return True


@pytest.fixture
def db(monkeypatch) -> FakeDb:
    fake = FakeDb()

    def transactional(fn):
        async def run(transaction):
            for _ in range(transaction.max_attempts):
                transaction.begin()
                result = await fn(transaction)
                if fake.commit(transaction):
                    return result
            raise ValueError("Failed to commit transaction")

        return run

    monkeypatch.setattr("google.cloud.firestore.async_transactional", transactional)
    return fake
