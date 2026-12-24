#!/bin/bash
#
# Provisioning script for the runnerforge-runner Packer image.
# Run ONCE during `packer build` on the temporary build VM.
# Output is baked into the image; runs as root via `sudo bash`.
#
# Order of operations:
#   1. Create the unprivileged `runner` user.
#   2. Install system packages the runner depends on, and (2b) the essential
#      libraries and tools jobs need but can't install without sudo.
#   3. Download + extract the GitHub Actions runner binary.
#   4. Run the runner's own dependency installer (still root).
#   5. Hand off ownership of /home/runner to the runner user.
#   6. Install Docker for workflows that use it.
#   7. Install the Cloud Ops Agent.
#   8. Turn off background updates and Ubuntu's user-namespace restriction.
#   9. Shrink the image.

set -euo pipefail # exit on error, undefined var, pipe failure

# --- Pinned versions ---
RUNNER_VERSION="2.339.1" # check https://github.com/actions/runner/releases
RUNNER_ARCH="x64"        # or arm64

# --- 0. Let the build VM's first boot finish ---
# cloud-init and unattended-upgrades use apt right after boot. Wait for the
# first, and for the apt lock instead of failing on it. The lock setting is
# removed again in step 9. cloud-init exits non-zero on mere warnings.
export DEBIAN_FRONTEND=noninteractive
export NEEDRESTART_SUSPEND=1 # no service restarts in the middle of the build
APT_LOCK_CONF=/etc/apt/apt.conf.d/99-packer-lock-timeout
echo 'DPkg::Lock::Timeout "300";' > "$APT_LOCK_CONF"
if command -v cloud-init > /dev/null; then
  timeout 300 cloud-init status --wait || true
fi

# --- 1. Create runner user ---
# --create-home creates /home/runner/ with default skeleton files
# --shell sets the default login shell (the runner expects bash)
useradd \
  --create-home \
  --shell /bin/bash \
  runner

# --append adds to listed groups WITHOUT replacing the user's existing groups.
# Without --append, --groups would REPLACE all groups — bad.
# TODO: revisit sudo membership — only some workflows need it; tighten if not needed.
# usermod \
#   --append \
#   --groups sudo \
#   runner

# --- 2. System dependencies the runner needs ---
# libicu-dev is required by the runner's .NET runtime.
# git is needed for actions/checkout.
apt-get update
apt-get install --yes \
  curl ca-certificates \
  git \
  libicu-dev

# --- 2b. Essential libraries and tools for jobs ---
# Rule: the image carries the system libraries and CLI tools that prebuilt
# toolchains (setup-* actions, mise, version managers) need to START, plus a
# compiler, because `runner` has no sudo and can't apt-get them in a job. It
# does NOT carry the toolchains themselves.
# Some of these are in the Ubuntu base today; they are listed anyway so a
# base-image change can't drop them silently. Keep this list in sync with
# ESSENTIAL_PACKAGES in .github/workflows/scripts/smoke-test.sh.
#   libatomic1      official Node builds (v25+) link libatomic.so.1
#   unzip           @actions/tool-cache refuses .zip archives without it (setup-bun)
#   zstd            @actions/cache falls back to gzip without it and misses zstd caches
#   xz-utils bzip2  .tar.xz / .tar.bz2 toolchain archives
#   jq              JSON in run: steps and composite actions
#   python3 python3-venv  system Python; venv is the only pip route without sudo (PEP 668)
#   build-essential gcc/g++/make: node-gyp, Python sdists, cgo, Rust linking
#   git-lfs         actions/checkout with lfs: true
#   openssh-client  git over SSH, deploy keys
#   gnupg           signature checks; today only present via the Ops Agent script
# --no-install-recommends keeps X libraries (xauth) and docs out.
apt-get install --yes --no-install-recommends \
  libatomic1 \
  unzip zstd xz-utils bzip2 \
  jq \
  python3 python3-venv \
  build-essential \
  git-lfs \
  openssh-client \
  gnupg

# --- 3. Download + extract the runner binary ---
RUNNER_DIR="/home/runner/actions-runner"
mkdir --parents "$RUNNER_DIR"
cd "$RUNNER_DIR"

RUNNER_URL="https://github.com/actions/runner/releases/download/v${RUNNER_VERSION}/actions-runner-linux-${RUNNER_ARCH}-${RUNNER_VERSION}.tar.gz"
# curl flags:
#   --fail        : exit non-zero on HTTP errors (default writes error page to stdout)
#   --silent      : no progress bar
#   --show-error  : but still show errors (paired with --silent)
#   --location    : follow redirects (GitHub releases redirect to a CDN)
#   --output      : write to file
curl --fail --silent --show-error --location \
  --output runner.tar.gz \
  "$RUNNER_URL"

# tar flags:
#   --extract     : extract mode
#   --gzip        : auto-decompress gzip
#   --file        : input file
tar --extract --gzip --file runner.tar.gz
rm runner.tar.gz

# --- 4. Runner's own dependency installer (root required) ---
# This installs .NET system deps via apt. Must run as root.
./bin/installdependencies.sh

# --- 5. Transfer ownership ---
# Everything above ran as root → all files in /home/runner are owned by root.
# Hand them over to the runner user so the runner process can read/write them.
# --recursive applies to all files and subdirectories.
# `runner:runner` is "owner:group" — both are the user we created in step 1.
chown --recursive runner:runner /home/runner

# --- 6. Install Docker ---
# Convenience script is acceptable here because the image is immutable —
# we bake one specific Docker version per build and don't update in place.
curl --fail --silent --show-error --location https://get.docker.com | sh

# --- 7. Install Cloud Ops Agent ---
# Ships VM logs (journalctl + /var/log) and basic system metrics to
# Cloud Logging and Cloud Monitoring. Without this, our startup script's
# `logger -t startup-script` output lives only in the serial console
# and is lost when the VM is deleted.
# Note that this adds extra delay to the build time by 30-60s, acceptable.
curl --fail --silent --show-error --location \
    --remote-name \
    https://dl.google.com/cloudagents/add-google-cloud-ops-agent-repo.sh
bash add-google-cloud-ops-agent-repo.sh --also-install
rm add-google-cloud-ops-agent-repo.sh

# Allow the runner user to run docker without sudo.
usermod --append --groups docker runner

# --- 8. Settings for a VM that runs one job ---
# Updates come with the next image. In a job they'd only take CPU, disk and
# the apt lock.
systemctl mask \
  apt-daily.timer apt-daily.service \
  apt-daily-upgrade.timer apt-daily-upgrade.service \
  unattended-upgrades.service
if command -v snap > /dev/null; then
  snap refresh --hold
fi

# Ubuntu 24.04 blocks unprivileged user namespaces through AppArmor, which
# breaks browser sandboxes (Chrome, Playwright, Electron) and rootless
# builds. Debian 12 allowed them. The VM is the security boundary here, and
# `runner` is root-equivalent anyway through the docker group.
echo 'kernel.apparmor_restrict_unprivileged_userns = 0' \
  > /etc/sysctl.d/99-runnerforge-userns.conf

# --- 9. Shrink the image ---
# Downloaded .debs and package lists aren't needed at runtime, and the boot
# disk is only 10 GB. (Docker's storage and _work are on the data disk.)
rm "$APT_LOCK_CONF"
apt-get clean
rm -rf /var/lib/apt/lists/*

# Free space on the boot disk, for tracking image growth in the Packer log.
df -h /

echo "Provisioning complete. Runner version: $RUNNER_VERSION"
