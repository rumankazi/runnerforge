"""Where runner VMs go (ADR-020): the VM project, subnetwork and account."""

import logging
import os
import subprocess
import sys

import pytest

from runnerforge.config import (
    parse_cap,
    validate_caps,
    validate_runner_vm_config,
)

CONTROL = "runnerforge"
POOL = "runnerforge-pool"
ZONE = "europe-west4-a"
SUBNET = "projects/runnerforge-pool/regions/europe-west4/subnetworks/pool"


@pytest.mark.parametrize(
    "sa_email",
    [
        "",
        "test-runner-vm@example.iam.gserviceaccount.com",
        # A self-host install's default compute account.
        "123-compute@developer.gserviceaccount.com",
    ],
)
def test_vms_in_the_control_project_take_any_account(sa_email):
    assert validate_runner_vm_config(CONTROL, CONTROL, ZONE, "", sa_email) == []


def test_vms_in_another_project_get_no_account():
    with pytest.raises(ValueError, match="RUNNER_VM_SA_EMAIL must be empty"):
        validate_runner_vm_config(
            CONTROL, POOL, ZONE, SUBNET, "runner@runnerforge.iam.gserviceaccount.com"
        )


@pytest.mark.parametrize(
    "subnetwork",
    [
        SUBNET,
        "regions/europe-west4/subnetworks/pool",
    ],
    ids=["with-project", "partial"],
)
def test_a_subnetwork_in_the_vm_projects_region_is_accepted(subnetwork, caplog):
    with caplog.at_level(logging.WARNING):
        assert validate_runner_vm_config(CONTROL, POOL, ZONE, subnetwork, "") == []
    assert not caplog.records


@pytest.mark.parametrize(
    ("subnetwork", "error"),
    [
        (
            "projects/runnerforge/regions/europe-west4/subnetworks/pool",
            "not the VM project runnerforge-pool",
        ),
        (
            "projects/runnerforge-pool/regions/us-central1/subnetworks/pool",
            "not europe-west4",
        ),
        ("pool", "must be"),
        ("global/networks/default", "must be"),
        ("regions/europe-west4/subnetworks/pool/extra", "must be"),
    ],
    ids=["other-project", "other-region", "bare-name", "network", "trailing"],
)
def test_a_subnetwork_elsewhere_is_refused(subnetwork, error):
    with pytest.raises(ValueError, match=error):
        validate_runner_vm_config(CONTROL, POOL, ZONE, subnetwork, "")


def test_another_project_without_a_subnetwork_warns(caplog):
    """Valid where the project has a default network; the insert fails
    loudly where it hasn't."""
    with caplog.at_level(logging.WARNING):
        warnings = validate_runner_vm_config(CONTROL, POOL, ZONE, "", "")
    [warning] = warnings
    assert warning == (
        "RUNNER_VM_SUBNETWORK is empty, so VMs in runnerforge-pool use its "
        "default network"
    )
    assert [r.message for r in caplog.records] == warnings


# --- global caps (ADR-020 step 5) ---


@pytest.mark.parametrize(("value", "cap"), [("0", 0), (" 10 ", 10)])
def test_parse_cap(value, cap):
    assert parse_cap("MAX_TOTAL_VMS", value) == cap


@pytest.mark.parametrize("value", ["", "-1", "ten", "1.5", "1_0"])
def test_parse_cap_rejects_anything_else(value):
    with pytest.raises(ValueError, match="MAX_TOTAL_VMS must be"):
        parse_cap("MAX_TOTAL_VMS", value)


@pytest.mark.parametrize(("vms", "vcpus"), [(0, 0), (10, 0), (0, 32)])
def test_a_foreign_vm_project_needs_both_caps(vms, vcpus):
    with pytest.raises(ValueError, match="must both be set"):
        validate_caps(CONTROL, POOL, "registry", "firestore", vms, vcpus)
    validate_caps(CONTROL, POOL, "registry", "firestore", 10, 32)


@pytest.mark.parametrize(
    ("admission", "job_store"), [("allowlist", "firestore"), ("registry", "none")]
)
@pytest.mark.parametrize(("vms", "vcpus"), [(10, 0), (0, 32)])
def test_caps_need_registry_admission_and_firestore(admission, job_store, vms, vcpus):
    with pytest.raises(ValueError, match="need ADMISSION=registry"):
        validate_caps(CONTROL, CONTROL, admission, job_store, vms, vcpus)


def test_caps_off_in_the_control_project_is_fine():
    validate_caps(CONTROL, CONTROL, "allowlist", "none", 0, 0)


def _import_handlers(**env: str) -> subprocess.CompletedProcess[str]:
    """Import the app's caps as a deploy would: from its environment."""
    script = (
        "from runnerforge.handlers import CAPS; "
        "print(CAPS.max_total_vms, CAPS.max_total_vcpus)"
    )
    return subprocess.run(
        [sys.executable, "-c", script],
        env={
            **os.environ,
            "ADMISSION": "registry",
            "JOB_STORE": "firestore",
            "MAX_TOTAL_VMS": "0",
            "MAX_TOTAL_VCPUS": "0",
            **env,
        },
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_environment_sets_the_enforced_caps():
    result = _import_handlers(MAX_TOTAL_VMS="10", MAX_TOTAL_VCPUS="32")
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ["10", "32"]


@pytest.mark.parametrize(
    ("env", "error"),
    [
        (
            {
                "RUNNER_VM_PROJECT_ID": POOL,
                "RUNNER_VM_SUBNETWORK": SUBNET,
                "RUNNER_VM_SA_EMAIL": "",
            },
            "must both be set",
        ),
        ({"MAX_TOTAL_VMS": "10", "JOB_STORE": "none"}, "need ADMISSION=registry"),
    ],
    ids=["pool-project-without-caps", "caps-without-a-ledger"],
)
def test_a_bad_deploy_fails_at_startup(env, error):
    result = _import_handlers(**env)
    assert result.returncode != 0
    assert error in result.stderr
