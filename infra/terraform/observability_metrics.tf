# Log-based metrics for the orchestrator. Every metric scopes to the
# Cloud Run revision serving traffic and to a single structured log message
# (or access-log shape). Label dimensions intentionally include fields the
# source code may not always populate yet — empty label values are valid in
# Cloud Logging and let dashboards/alerts slice on future-emitted fields
# without panel rewrites.

locals {
  # Every metric scopes to the orchestrator Cloud Run service. Concrete
  # filter clauses (jsonPayload.message=..., httpRequest.requestMethod=...)
  # are appended per-metric in the resource bodies below.
  log_metric_resource_filter = <<-EOT
    resource.type="cloud_run_revision"
    resource.labels.service_name="${google_cloud_run_v2_service.orchestrator.name}"
  EOT
}

# ---------------------------------------------------------------------------
# VM lifecycle — create
# ---------------------------------------------------------------------------

# Counts every submitted VM creation request. Sliced by machine_type and
# image_version so dashboards can attribute provisioning load to runner
# shape and image revision.
resource "google_logging_metric" "vm_creation_count" {
  name   = "vm_creation_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Submitted VM creation"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
    labels {
      key        = "machine_type"
      value_type = "STRING"
    }
    labels {
      key        = "image_version"
      value_type = "STRING"
    }
    # `spot` is added out-of-band via `gcloud logging metrics update` to avoid
    # the Google provider's destroy+create on metric_descriptor.labels changes.
    # See [[feedback-tf-pre-apply-validation]] for the gotcha + workaround.
    labels {
      key        = "spot"
      value_type = "STRING"
    }
  }

  label_extractors = {
    "machine_type"  = "EXTRACT(jsonPayload.machine_type)"
    "image_version" = "EXTRACT(jsonPayload.image_version)"
    "spot"          = "EXTRACT(jsonPayload.spot)"
  }
}

# Counts terminal outcomes of VM creation operations: success, failure,
# timeout. `error_code` populates only on failures (empty otherwise) — the
# source of truth for "VM creation failure rate" alerting.
resource "google_logging_metric" "vm_creation_outcome_count" {
  name   = "vm_creation_outcome_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="VM creation outcome"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
    labels {
      key        = "outcome"
      value_type = "STRING"
    }
    labels {
      key        = "machine_type"
      value_type = "STRING"
    }
    labels {
      key        = "image_version"
      value_type = "STRING"
    }
    labels {
      key        = "error_code"
      value_type = "STRING"
    }
    # `spot` is added out-of-band via `gcloud logging metrics update` to avoid
    # the Google provider's destroy+create on metric_descriptor.labels changes.
    # See [[feedback-tf-pre-apply-validation]] for the gotcha + workaround.
    labels {
      key        = "spot"
      value_type = "STRING"
    }
  }

  label_extractors = {
    "outcome"       = "EXTRACT(jsonPayload.outcome)"
    "machine_type"  = "EXTRACT(jsonPayload.machine_type)"
    "image_version" = "EXTRACT(jsonPayload.image_version)"
    "error_code"    = "EXTRACT(jsonPayload.error_code)"
    "spot"          = "EXTRACT(jsonPayload.spot)"
  }
}

# ---------------------------------------------------------------------------
# VM lifecycle — delete
# ---------------------------------------------------------------------------

# Counts every submitted VM deletion request. The `reason` label slices
# webhook-completion deletions from orphan deletions by the reconciler
# (`reconcile`, every 5 min) and the daily sweep (`sweep`). Sustained growth
# on either signals VMs the webhook path didn't delete.
resource "google_logging_metric" "vm_deletion_count" {
  name   = "vm_deletion_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Submitted VM deletion"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
    labels {
      key        = "reason"
      value_type = "STRING"
    }
  }

  label_extractors = {
    "reason" = "EXTRACT(jsonPayload.reason)"
  }
}

# ---------------------------------------------------------------------------
# Runner registration latency — backs the Time-to-Register SLO + dashboards
# ---------------------------------------------------------------------------

# End-to-end view: distribution of seconds between GitHub job creation and
# runner pickup. Includes GitHub-side webhook delivery delay so degradations
# here can't cleanly be attributed to our service. Kept as a tracking
# dashboard metric only — the SLO points at `runner_readiness_seconds`
# below, which strips the GitHub-side delay.
resource "google_logging_metric" "time_to_runner_seconds" {
  name   = "time_to_runner_seconds"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Time for runner to be picked up by github"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "DISTRIBUTION"
    unit        = "s"
    labels {
      key        = "machine_type"
      value_type = "STRING"
    }
    labels {
      key        = "image_version"
      value_type = "STRING"
    }
  }

  value_extractor = "EXTRACT(jsonPayload.time_to_runner_seconds)"

  label_extractors = {
    "machine_type"  = "EXTRACT(jsonPayload.machine_type)"
    "image_version" = "EXTRACT(jsonPayload.image_version)"
  }

  bucket_options {
    exponential_buckets {
      num_finite_buckets = 12
      growth_factor      = 2.0
      scale              = 1.0
    }
  }
}

# On-our-side latency: from the moment we received the queued webhook to
# the moment GitHub stamped `started_at` on the job. Strips GitHub's
# queued-webhook delivery delay (which polluted `time_to_runner_seconds`
# as an SLO signal). Source of the Time-to-Register SLO since this PR.
resource "google_logging_metric" "runner_readiness_seconds" {
  name   = "runner_readiness_seconds"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Runner registration outcome"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "DISTRIBUTION"
    unit        = "s"
    labels {
      key        = "machine_type"
      value_type = "STRING"
    }
    labels {
      key        = "image_version"
      value_type = "STRING"
    }
  }

  value_extractor = "EXTRACT(jsonPayload.runner_readiness_seconds)"

  label_extractors = {
    "machine_type"  = "EXTRACT(jsonPayload.machine_type)"
    "image_version" = "EXTRACT(jsonPayload.image_version)"
  }

  bucket_options {
    exponential_buckets {
      num_finite_buckets = 12
      growth_factor      = 2.0
      scale              = 1.0
    }
  }
}

# Observation-only: GitHub-side delay firing the `queued` webhook. Computed
# as `queued_received_at - workflow_job.created_at`. Not alertable (it's
# GitHub's responsibility, not ours), but tracking it lets us correlate
# "our SLO got worse" with "GitHub got slower at delivering webhooks."
resource "google_logging_metric" "github_queued_delivery_lag_seconds" {
  name   = "github_queued_delivery_lag_seconds"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Runner registration outcome"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "DISTRIBUTION"
    unit        = "s"
  }

  value_extractor = "EXTRACT(jsonPayload.github_queued_delivery_lag_seconds)"

  bucket_options {
    exponential_buckets {
      num_finite_buckets = 12
      growth_factor      = 2.0
      scale              = 1.0
    }
  }
}

# Observation-only: GitHub-side delay firing the `in_progress` webhook.
# Computed as `in_progress_received_at - workflow_job.started_at`. Same
# rationale as the queued lag metric.
resource "google_logging_metric" "github_in_progress_delivery_lag_seconds" {
  name   = "github_in_progress_delivery_lag_seconds"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Runner registration outcome"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "DISTRIBUTION"
    unit        = "s"
  }

  value_extractor = "EXTRACT(jsonPayload.github_in_progress_delivery_lag_seconds)"

  bucket_options {
    exponential_buckets {
      num_finite_buckets = 12
      growth_factor      = 2.0
      scale              = 1.0
    }
  }
}

# ---------------------------------------------------------------------------
# Webhook traffic — RED-method signals and rejection visibility
# ---------------------------------------------------------------------------

# Counts every POST to /webhook the access-log middleware records. The
# `response_status_code` label slices 2xx (accepted) from 4xx (rejected:
# HMAC failures, malformed payloads). Used as the denominator for
# rejection-ratio alerts and as the request-rate signal on dashboards.
resource "google_logging_metric" "webhook_request_count" {
  name   = "webhook_request_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="POST /webhook"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
    labels {
      key        = "response_status_code"
      value_type = "STRING"
    }
  }

  label_extractors = {
    "response_status_code" = "EXTRACT(httpRequest.status)"
  }
}

# Counts /webhook requests we explicitly rejected (4xx). Separate from
# webhook_request_count to make "ratio of rejected" easy to alert on
# without complex filter math. A sustained non-zero rate signals HMAC
# rotation desync or GitHub payload-schema drift — both real availability
# incidents that the SLO availability signal (5xx-only) intentionally
# does not catch.
resource "google_logging_metric" "webhook_rejection_count" {
  name   = "webhook_rejection_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="POST /webhook"
    httpRequest.status>=400
    httpRequest.status<500
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
    labels {
      key        = "response_status_code"
      value_type = "STRING"
    }
  }

  label_extractors = {
    "response_status_code" = "EXTRACT(httpRequest.status)"
  }
}

# ---------------------------------------------------------------------------
# Sweep — orphan VM cleanup health
# ---------------------------------------------------------------------------

# Per-scan count of active RunnerForge VMs. Distribution captures the
# fluctuating live fleet size between scans; dashboards plot this as a
# gauge-like trend.
resource "google_logging_metric" "runner_vm_count" {
  name   = "runner_vm_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="VM list scan"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "DISTRIBUTION"
    unit        = "1"
  }

  value_extractor = "EXTRACT(jsonPayload.runnerforge_vm_count)"

  bucket_options {
    exponential_buckets {
      num_finite_buckets = 12
      growth_factor      = 2.0
      scale              = 1.0
    }
  }
}

# Per-sweep count of VMs the sweep inspected. Indicates how much work each
# hourly sweep does — sustained growth here means orphans aren't being
# cleaned and the fleet is accumulating.
resource "google_logging_metric" "sweep_checked_count" {
  name   = "sweep_checked_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Sweep completed"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "DISTRIBUTION"
    unit        = "1"
  }

  value_extractor = "EXTRACT(jsonPayload.checked)"

  bucket_options {
    exponential_buckets {
      num_finite_buckets = 12
      growth_factor      = 2.0
      scale              = 1.0
    }
  }
}

# Per-sweep count of VMs the sweep deleted. Non-zero values are normal
# (race between webhook-deletion and sweep); spikes indicate the webhook
# path is failing to delete completed runners.
resource "google_logging_metric" "sweep_deleted_count" {
  name   = "sweep_deleted_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Sweep completed"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "DISTRIBUTION"
    unit        = "1"
  }

  value_extractor = "EXTRACT(jsonPayload.deleted)"

  bucket_options {
    exponential_buckets {
      num_finite_buckets = 12
      growth_factor      = 2.0
      scale              = 1.0
    }
  }
}

# Per-sweep count of errors. The sweep continues on individual failures
# and tallies them; sustained non-zero error counts mean the sweep itself
# is degraded (e.g., compute API throttling, IAM regression).
resource "google_logging_metric" "sweep_error_count" {
  name   = "sweep_error_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Sweep completed"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "DISTRIBUTION"
    unit        = "1"
  }

  value_extractor = "EXTRACT(jsonPayload.error_count)"

  bucket_options {
    exponential_buckets {
      num_finite_buckets = 12
      growth_factor      = 2.0
      scale              = 1.0
    }
  }
}

# Per-run count of job records the reconciler newly marked stuck (vm missing,
# or preempted before pickup). Each run is one point, so the point count is
# also the run count. Sustained non-zero values mean jobs are being stranded
# (Spot preemptions before pickup, lost VMs).
resource "google_logging_metric" "reconcile_stuck_count" {
  name   = "reconcile_stuck_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Reconcile completed"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "DISTRIBUTION"
    unit        = "1"
  }

  value_extractor = "EXTRACT(jsonPayload.stuck)"

  bucket_options {
    exponential_buckets {
      num_finite_buckets = 12
      growth_factor      = 2.0
      scale              = 1.0
    }
  }
}

# Per-run count of records the reconciler failed on (each is retried later).
# Sustained non-zero values mean GitHub or GCE calls are failing for it.
resource "google_logging_metric" "reconcile_error_count" {
  name   = "reconcile_error_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Reconcile completed"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "DISTRIBUTION"
    unit        = "1"
  }

  value_extractor = "EXTRACT(jsonPayload.error_count)"

  bucket_options {
    exponential_buckets {
      num_finite_buckets = 12
      growth_factor      = 2.0
      scale              = 1.0
    }
  }
}

# One per reconciler run (Cloud Scheduler, every 5 minutes): about 12 an hour.
# A gap means the Scheduler job or /reconcile stopped. A plain counter, so a
# chart can sum it exactly (increase() on a distribution's count extrapolates).
resource "google_logging_metric" "reconcile_run_count" {
  name   = "reconcile_run_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Reconcile completed"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
  }
}

# Per-run count of VMs the capacity pass started: for deferred jobs, and for
# jobs whose VM another job took or GCE never made (ADR-019). Always 0 with
# ADMISSION=allowlist.
resource "google_logging_metric" "reconcile_started_count" {
  name   = "reconcile_started_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Reconcile completed"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "DISTRIBUTION"
    unit        = "1"
  }

  value_extractor = "EXTRACT(jsonPayload.started)"

  bucket_options {
    exponential_buckets {
      num_finite_buckets = 12
      growth_factor      = 2.0
      scale              = 1.0
    }
  }
}

# Orphan VMs the reconciler deleted per run: runners GitHub no longer lists,
# or lists idle with no job they could take. Sustained non-zero means VMs are
# outliving their jobs (cancelled before pickup, lost completed webhooks).
resource "google_logging_metric" "reconcile_orphans_deleted_count" {
  name   = "reconcile_orphans_deleted_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Reconcile completed"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "DISTRIBUTION"
    unit        = "1"
  }

  value_extractor = "EXTRACT(jsonPayload.orphans_deleted)"

  bucket_options {
    exponential_buckets {
      num_finite_buckets = 12
      growth_factor      = 2.0
      scale              = 1.0
    }
  }
}

# ---------------------------------------------------------------------------
# Lost-webhook detection — "queued events accepted vs. queued events that
# reached a decision". webhook_event_count counts every RunnerForge webhook
# the handler accepts (after the allow-list in allowlist mode; every one in
# registry mode, where admission runs after it), sliced by event_type.
# queued_outcome_count counts decisions. Sustained divergence for queued
# means the orchestrator is silently dropping work GitHub thinks it delivered.
# ---------------------------------------------------------------------------

# Numerator of lost_webhook_ratio: one "Queued webhook outcome" line per
# queued event that reached a decision (vm_submitted / already_exists /
# policy_rejected / already_completed, and with ADMISSION=registry rejected /
# deferred). A queued event with no outcome (exception, crash) is the only
# thing that should count as lost; deliberate no-VM decisions are not, so
# admission rejections don't lower the ratio.
resource "google_logging_metric" "queued_outcome_count" {
  name   = "queued_outcome_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Queued webhook outcome"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
    labels {
      key        = "outcome"
      value_type = "STRING"
    }
  }

  label_extractors = {
    "outcome" = "EXTRACT(jsonPayload.outcome)"
  }
}

# Queued jobs that got no VM when their webhook came, by outcome and reason:
# `rejected` (not_registered, pending, suspended, github_inactive, limit_size,
# registry_unavailable, slots_unavailable) and `deferred` (limit_concurrency,
# pool_full, slots_unavailable). A separate metric, because adding a label to
# queued_outcome_count would replace it. `rejected` with registry_unavailable
# or slots_unavailable is a lost job, and alerts; the rest are the dashboard's.
resource "google_logging_metric" "queued_rejection_count" {
  name   = "queued_rejection_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Queued webhook outcome"
    jsonPayload.outcome=("rejected" OR "deferred")
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
    labels {
      key        = "outcome"
      value_type = "STRING"
    }
    labels {
      key        = "reason"
      value_type = "STRING"
    }
  }

  label_extractors = {
    "outcome" = "EXTRACT(jsonPayload.outcome)"
    "reason"  = "EXTRACT(jsonPayload.reason)"
  }
}

resource "google_logging_metric" "webhook_event_count" {
  name   = "webhook_event_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Webhook event received"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
    labels {
      key        = "event_type"
      value_type = "STRING"
    }
  }

  label_extractors = {
    "event_type" = "EXTRACT(jsonPayload.event_type)"
  }
}

# ---------------------------------------------------------------------------
# Machine policy + spot — surfaces the orchestrator-side decisions and
# the GCE-side spot-reclaim signal. `vm_preemption_count` reads the GCE
# audit log (different resource type than the orchestrator logs above);
# `machine_policy_reject_count` and `job_preempted_count` filter on the
# structured orchestrator logs added in PR 1 and PR 3 respectively.
# ---------------------------------------------------------------------------

# Counts every `handle_queued` rejection of an incoming workflow's label set:
# unknown tokens, conflicting machine selectors, invalid-machine-type (cache
# miss). The `reason` label distinguishes the three cases. Non-zero baseline
# = user-side typos / cost guardrail working as intended; spikes = either a
# GCE machine-types-cache regression OR a bad batch of workflow YAML.
resource "google_logging_metric" "machine_policy_reject_count" {
  name   = "machine_policy_reject_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Machine policy rejected"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
    labels {
      key        = "reason"
      value_type = "STRING"
    }
  }

  label_extractors = {
    "reason" = "EXTRACT(jsonPayload.reason)"
  }
}

# Counts the PR 3 cross-check outcomes — `handle_completed` confirmed via
# the GCE audit log that a failed/cancelled job's runner was reclaimed by
# the Spot scheduler. Subset of `vm_preemption_count` below: only fires for
# preemptions that interrupted an active job (vs idle-VM preemption between
# jobs). `conclusion` label slices "failure" (GH gave up) vs "cancelled"
# (user/GH cancelled, often after seeing the runner hang).
resource "google_logging_metric" "job_preempted_count" {
  name   = "job_preempted_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Job ended due to spot preemption"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
    labels {
      key        = "conclusion"
      value_type = "STRING"
    }
  }

  label_extractors = {
    "conclusion" = "EXTRACT(jsonPayload.conclusion)"
  }
}

# Counts every GCE-side preemption event on a RunnerForge VM. Reads the
# Cloud Audit Log (so the resource filter targets `gce_instance`, not the
# orchestrator's `cloud_run_revision`). Substring filter on the resource
# name path catches all runner VMs (named `runnerforge-<run>-<job>-<attempt>`
# and provisioned only by the orchestrator). Sliced by `zone` since runner
# VMs are zone-bound and per-zone capacity pressure drives preemption rate.
resource "google_logging_metric" "vm_preemption_count" {
  name   = "vm_preemption_count"
  filter = <<-EOT
    resource.type="gce_instance"
    protoPayload.methodName="compute.instances.preempted"
    protoPayload.resourceName:"instances/runnerforge-"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
    labels {
      key        = "zone"
      value_type = "STRING"
    }
  }

  label_extractors = {
    "zone" = "EXTRACT(resource.labels.zone)"
  }
}

# Job store writes (ADR-018) that failed: webhook writes, plus the
# reconciler's patch and completed/in_progress facts (its reads log "Job store
# read failed" and aren't counted). `vm` and `preempted` facts are excluded
# below from every caller, the reconciler's retried verdicts included. A
# failed write alone never blocks a job (without a slot, the job waits or is
# rejected: slot_decision_count, queued_rejection_count); a sustained run of
# them means job records are going missing. Background-task writes (the VM watcher's `vm`, the
# cross-check's `preempted`) are excluded on purpose: they run after the
# response with CPU throttled (cpu_idle), so their 2 s timeout can fire late
# even when the write landed (seen 2026-10-30), and they'd make this noisy.
resource "google_logging_metric" "job_store_write_failure_count" {
  name   = "job_store_write_failure_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Job store write failed"
    NOT jsonPayload.operation=~"^record_fact:(vm|preempted)$"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
    labels {
      key        = "operation"
      value_type = "STRING"
    }
    labels {
      key        = "error_class"
      value_type = "STRING"
    }
  }

  label_extractors = {
    "operation"   = "EXTRACT(jsonPayload.operation)"
    "error_class" = "EXTRACT(jsonPayload.error_class)"
  }
}

# ---------------------------------------------------------------------------
# Serial logging (ADR-020 step 4) — off when the job starts
# ---------------------------------------------------------------------------

# One per attempt to turn a VM's serial-port-logging-enable off: the
# in_progress webhook (`trigger` in_progress, `reason` webhook) and the
# reconciler's catch-up (`trigger` reconcile, `reason` busy, aged or
# runner_busy).
# `project_id` tells the control and pool projects apart after the step 6
# cutover. Labels are set now because adding one later recreates the metric.
resource "google_logging_metric" "serial_logging_outcome_count" {
  name   = "serial_logging_outcome_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Serial logging outcome"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
    labels {
      key        = "outcome"
      value_type = "STRING"
    }
    labels {
      key        = "trigger"
      value_type = "STRING"
    }
    labels {
      key        = "reason"
      value_type = "STRING"
    }
    labels {
      key        = "project_id"
      value_type = "STRING"
    }
    labels {
      key        = "error_class"
      value_type = "STRING"
    }
  }

  label_extractors = {
    "outcome"     = "EXTRACT(jsonPayload.outcome)"
    "trigger"     = "EXTRACT(jsonPayload.trigger)"
    "reason"      = "EXTRACT(jsonPayload.reason)"
    "project_id"  = "EXTRACT(jsonPayload.project_id)"
    "error_class" = "EXTRACT(jsonPayload.error_class)"
  }
}

# ---------------------------------------------------------------------------
# Slot ledger (ADR-020 step 5): which runner VMs hold a slot, in Firestore
# ---------------------------------------------------------------------------

# One per slot decision, from the webhook and from the reconciler's starts
# (`source`). `unavailable` means the ledger gave no answer in time: a
# tenant's job is deferred, and the allow-listed owner's runs
# without a slot. Labels are set now because adding one later recreates the
# metric. No installation label: the log line has it.
resource "google_logging_metric" "slot_decision_count" {
  name   = "slot_decision_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Slot decision"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
    labels {
      key        = "outcome"
      value_type = "STRING"
    }
    labels {
      key        = "source"
      value_type = "STRING"
    }
    labels {
      key        = "error_class"
      value_type = "STRING"
    }
  }

  label_extractors = {
    "outcome"     = "EXTRACT(jsonPayload.outcome)"
    "source"      = "EXTRACT(jsonPayload.source)"
    "error_class" = "EXTRACT(jsonPayload.error_class)"
  }
}

# How long a slot decision took. The webhook allows it 1 to 3 s (GitHub gives
# up on the whole request after 10 s), a reconciler start 3 s; past that it
# is `unavailable`. `skipped` decisions never asked and carry no duration.
resource "google_logging_metric" "slot_decision_duration_ms" {
  name   = "slot_decision_duration_ms"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Slot decision"
    jsonPayload.duration_ms>=0
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "DISTRIBUTION"
    unit        = "ms"
    labels {
      key        = "outcome"
      value_type = "STRING"
    }
    labels {
      key        = "source"
      value_type = "STRING"
    }
  }

  value_extractor = "EXTRACT(jsonPayload.duration_ms)"

  label_extractors = {
    "outcome" = "EXTRACT(jsonPayload.outcome)"
    "source"  = "EXTRACT(jsonPayload.source)"
  }

  bucket_options {
    exponential_buckets {
      num_finite_buckets = 18
      growth_factor      = 1.5
      scale              = 10.0
    }
  }
}

# VMs holding a slot after each reconciler run's repair, every 5 minutes.
# Should follow runner_vm_count: a lasting gap means the ledger is wrong.
resource "google_logging_metric" "slot_holders" {
  name   = "slot_holders"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Slot repair"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "DISTRIBUTION"
    unit        = "1"
  }

  value_extractor = "EXTRACT(jsonPayload.holders)"

  bucket_options {
    exponential_buckets {
      num_finite_buckets = 12
      growth_factor      = 2.0
      scale              = 1.0
    }
  }
}

# Repairs that found at least one VM nobody held and gave it a slot. One now
# and then is a job that started while the ledger was down; run after run
# means VMs are being made around the ledger.
resource "google_logging_metric" "slot_adoption_run_count" {
  name   = "slot_adoption_run_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Slot repair"
    jsonPayload.adopted>0
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
  }
}

# Repairs that failed. Slots of VMs that ended without a completed webhook
# aren't freed until one succeeds (or they expire), and that run starts only
# the allow-listed owner's waiting jobs.
resource "google_logging_metric" "slot_repair_failure_count" {
  name   = "slot_repair_failure_count"
  filter = <<-EOT
    ${local.log_metric_resource_filter}
    jsonPayload.message="Slot repair failed"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
    labels {
      key        = "error_class"
      value_type = "STRING"
    }
  }

  label_extractors = {
    "error_class" = "EXTRACT(jsonPayload.error_class)"
  }
}

# Cloud Monitoring SLOs and alert policies that reference a log-based metric
# validate the metric exists at create time, but log-based metrics take up
# to ~10 minutes to become queryable after creation. On a fresh apply, that
# lag races the dependent resources and the API returns
# "Cannot find metric(s) that match type = ...". Block dependent resources
# behind this sleep so the metric registry has time to catch up.
resource "time_sleep" "wait_for_log_metrics" {
  # One list, used for both ordering and re-triggering: references in
  # triggers already make this sleep wait for every metric. time_sleep only
  # sleeps on create, so keying it on the metric names is what re-runs the
  # sleep when a metric is added (otherwise an alert switched to a new metric
  # in the same apply would race its registration).
  triggers = {
    log_metrics = join(",", [
      google_logging_metric.vm_creation_count.name,
      google_logging_metric.vm_creation_outcome_count.name,
      google_logging_metric.vm_deletion_count.name,
      google_logging_metric.time_to_runner_seconds.name,
      google_logging_metric.runner_readiness_seconds.name,
      google_logging_metric.github_queued_delivery_lag_seconds.name,
      google_logging_metric.github_in_progress_delivery_lag_seconds.name,
      google_logging_metric.webhook_request_count.name,
      google_logging_metric.webhook_rejection_count.name,
      google_logging_metric.webhook_event_count.name,
      google_logging_metric.runner_vm_count.name,
      google_logging_metric.sweep_checked_count.name,
      google_logging_metric.sweep_deleted_count.name,
      google_logging_metric.sweep_error_count.name,
      google_logging_metric.machine_policy_reject_count.name,
      google_logging_metric.job_preempted_count.name,
      google_logging_metric.vm_preemption_count.name,
      google_logging_metric.queued_outcome_count.name,
      google_logging_metric.queued_rejection_count.name,
      google_logging_metric.job_store_write_failure_count.name,
      google_logging_metric.reconcile_stuck_count.name,
      google_logging_metric.reconcile_error_count.name,
      google_logging_metric.serial_logging_outcome_count.name,
      google_logging_metric.slot_decision_count.name,
      google_logging_metric.slot_adoption_run_count.name,
      google_logging_metric.slot_repair_failure_count.name,
    ])
  }

  create_duration = "120s"
}
