# Alert policies for the orchestrator. Three load-bearing alerts route to
# email (page-equivalent at this scale) plus one soft-warning that observes
# cold-start latency without paging on quiet periods.

# Fast burn (10x) on the availability SLO. With a 1h lookback the SLO
# would exhaust its monthly error budget in roughly 3 days at this rate —
# action is required well before that. select_slo_burn_rate is the
# Monitoring-native filter for SLO burn signals; no aggregation needed
# because the SLO already yields a single time series.
resource "google_monitoring_alert_policy" "availability_burn_rate" {
  display_name = "Availability SLO fast burn (10x over 1h)"
  combiner     = "OR"
  severity     = "CRITICAL"

  conditions {
    display_name = "Burn rate > 10 over 1h"
    condition_threshold {
      filter          = "select_slo_burn_rate(\"${google_monitoring_slo.availability.name}\", \"3600s\")"
      comparison      = "COMPARISON_GT"
      threshold_value = 10
      duration        = "0s"
    }
  }

  notification_channels = [google_monitoring_notification_channel.email.name]
  alert_strategy {
    auto_close = "1800s"
  }
}

# Fast burn (10x) on the time-to-register SLO. Same shape as the
# availability burn-rate; separate policy so notifications carry the right
# title and runbooks can branch on which SLI degraded.
resource "google_monitoring_alert_policy" "time_to_register_burn_rate" {
  display_name = "Time-to-Register SLO fast burn (10x over 1h)"
  combiner     = "OR"
  severity     = "CRITICAL"

  conditions {
    display_name = "Burn rate > 10 over 1h"
    condition_threshold {
      filter          = "select_slo_burn_rate(\"${google_monitoring_slo.time_to_register.name}\", \"3600s\")"
      comparison      = "COMPARISON_GT"
      threshold_value = 10
      duration        = "0s"
    }
  }

  notification_channels = [google_monitoring_notification_channel.email.name]
  alert_strategy {
    auto_close = "1800s"
  }
}

# Ratio of VM creation outcomes that ended in failure or timeout, over a
# 5-minute window. Total denominator is every outcome event so the ratio
# is intuitive (failures + timeouts / all). DELTA counters need an
# ALIGN_RATE aligner with a SUM reducer to collapse per-label streams.
resource "google_monitoring_alert_policy" "vm_creation_failure_ratio" {
  # Wait for the log-based metric to become queryable. The alert API
  # rejects references to metrics that exist in TF state but haven't yet
  # propagated to the metric registry (~10min worst case).
  depends_on = [time_sleep.wait_for_log_metrics]

  display_name = "VM creation failure ratio > 5% (5m)"
  combiner     = "OR"
  severity     = "ERROR"

  conditions {
    display_name = "failure+timeout / total > 5%"
    condition_threshold {
      filter             = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.vm_creation_outcome_count.name}\" resource.type=\"cloud_run_revision\" metric.label.outcome=monitoring.regex.full_match(\"failure|timeout\")"
      denominator_filter = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.vm_creation_outcome_count.name}\" resource.type=\"cloud_run_revision\""
      comparison         = "COMPARISON_GT"
      threshold_value    = 0.05
      duration           = "300s"

      aggregations {
        alignment_period     = "300s"
        per_series_aligner   = "ALIGN_RATE"
        cross_series_reducer = "REDUCE_SUM"
      }
      denominator_aggregations {
        alignment_period     = "300s"
        per_series_aligner   = "ALIGN_RATE"
        cross_series_reducer = "REDUCE_SUM"
      }
    }
  }

  notification_channels = [google_monitoring_notification_channel.email.name]
}

# Cold-start latency soft warning. The metric only emits samples on cold
# starts, so during warm-stay periods there is no data — and that's
# expected behaviour, not a degraded signal. evaluation_missing_data set
# to INACTIVE prevents the policy from opening or holding an incident
# during quiet times. Threshold 30s is a placeholder until we have
# baseline data; re-tune after a week of observations.
resource "google_monitoring_alert_policy" "cold_start_p95" {
  display_name = "Cold-start latency p95 > 30s (5m)"
  combiner     = "OR"
  severity     = "WARNING"

  conditions {
    display_name = "startup_latencies p95 over 30s"
    condition_threshold {
      filter                  = "metric.type=\"run.googleapis.com/container/startup_latencies\" resource.type=\"cloud_run_revision\" resource.labels.service_name=\"${google_cloud_run_v2_service.orchestrator.name}\""
      comparison              = "COMPARISON_GT"
      threshold_value         = 30000
      duration                = "300s"
      evaluation_missing_data = "EVALUATION_MISSING_DATA_INACTIVE"

      aggregations {
        alignment_period     = "300s"
        per_series_aligner   = "ALIGN_PERCENTILE_95"
        cross_series_reducer = "REDUCE_MAX"
      }
    }
  }

  notification_channels = [google_monitoring_notification_channel.email.name]
}

# NOTE: sweep_liveness alert intentionally NOT included. Cloud Monitoring
# caps condition_absent.duration at 23h30m, but our sweep cadence is daily
# (intentional, set in PR #75 for cost reasons). Any duration ≤ 23h30m
# would false-fire every day between hour 23h30m and the next sweep at
# 00:12 — a 30-min nightly email-spam window during normal operation.
# Cloud Scheduler doesn't natively notify on missed runs either.
# Mitigation today: the "Sweep & cleanup" section on the dashboard
# (sweep_checked_count, sweep_deleted_count, sweep_error_count panels)
# is the visibility layer for "did sweep fire and how did it go?".
# Re-evaluate when we have a dead-man's-switch pattern that fits the
# 23h30m cap (e.g., a hourly-written heartbeat metric paired with a
# daily aggregate-count threshold alert).

# Webhook 4xx rejections above the expected scanner baseline. /webhook is a
# public endpoint and attracts background probe traffic, so some rate of 4xx
# is normal. Sustained high volume signals HMAC rotation desync or GitHub
# payload-schema drift — both real availability incidents the SLO doesn't
# catch by design. Threshold (50/10m = 5/min) is conservative; tighten once
# we have weeks of observed baseline.
resource "google_monitoring_alert_policy" "webhook_rejection_rate" {
  display_name = "Webhook rejections > 5/min (10m)"
  combiner     = "OR"
  severity     = "WARNING"

  conditions {
    display_name = "Sustained webhook rejection rate"
    condition_threshold {
      filter          = "metric.type=\"logging.googleapis.com/user/webhook_rejection_count\" resource.type=\"cloud_run_revision\""
      comparison      = "COMPARISON_GT"
      threshold_value = 50
      duration        = "600s"

      aggregations {
        alignment_period     = "600s"
        per_series_aligner   = "ALIGN_DELTA"
        cross_series_reducer = "REDUCE_SUM"
      }
    }
  }

  notification_channels = [google_monitoring_notification_channel.email.name]
}

# Lost-webhook detection: queued events that reached a decision ("Queued
# webhook outcome": VM submitted, duplicate, label-policy rejection, and with
# ADMISSION=registry an admission rejection or deferral) over queued events
# accepted ("Webhook event received", logged after the installation
# allow-list in allowlist mode, before admission in registry mode). Should sit at 1.0; a sustained drop below 0.9
# means queued events are failing before any decision (token errors, crashes)
# and those jobs hang in "queued" because GitHub doesn't auto-retry.
# Deliberate rejections are counted by machine_policy_reject_count instead;
# policy_reject_storm (below) pages if every queued job is being rejected.
# Rolling the orchestrator back below the release that logs "Queued webhook
# outcome" empties the numerator and fires this alert.
resource "google_monitoring_alert_policy" "lost_webhook_ratio" {
  display_name = "Lost-webhook ratio < 0.9 (5m)"
  combiner     = "OR"
  severity     = "ERROR"

  conditions {
    display_name = "Queued outcomes / queued webhooks < 0.9"
    condition_threshold {
      filter             = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.queued_outcome_count.name}\" resource.type=\"cloud_run_revision\""
      denominator_filter = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.webhook_event_count.name}\" resource.type=\"cloud_run_revision\" metric.label.event_type=\"queued\""
      comparison         = "COMPARISON_LT"
      threshold_value    = 0.9
      duration           = "300s"
      # Suppress the alert when no queued webhooks arrived — at our volume
      # the orchestrator can sit idle for hours, and an empty denominator
      # would otherwise trip the < 0.9 check on zero/zero.
      evaluation_missing_data = "EVALUATION_MISSING_DATA_INACTIVE"

      aggregations {
        alignment_period     = "300s"
        per_series_aligner   = "ALIGN_RATE"
        cross_series_reducer = "REDUCE_SUM"
      }
      denominator_aggregations {
        alignment_period     = "300s"
        per_series_aligner   = "ALIGN_RATE"
        cross_series_reducer = "REDUCE_SUM"
      }
    }
  }

  notification_channels = [google_monitoring_notification_channel.email.name]
  depends_on            = [time_sleep.wait_for_log_metrics]
}

# Cloud Run instance count approaching max_instances=50 (80% threshold).
# Gives time to consider raising the cap before requests start failing
# because no more instances can spin up. Saturation at the instance level is
# the upstream signal; per-instance request concurrency (capped at 10)
# saturates first but Cloud Run will still scale out — instance_count
# approaching max is the actual ceiling.
resource "google_monitoring_alert_policy" "instance_saturation" {
  display_name = "Cloud Run instance count > 40 (80% of max=50)"
  combiner     = "OR"
  severity     = "WARNING"

  conditions {
    display_name = "Sustained instance count near cap"
    condition_threshold {
      filter          = "metric.type=\"run.googleapis.com/container/instance_count\" resource.type=\"cloud_run_revision\" resource.label.\"service_name\"=\"${google_cloud_run_v2_service.orchestrator.name}\""
      comparison      = "COMPARISON_GT"
      threshold_value = 40
      duration        = "600s"

      aggregations {
        alignment_period     = "60s"
        per_series_aligner   = "ALIGN_MAX"
        cross_series_reducer = "REDUCE_MAX"
      }
    }
  }

  notification_channels = [google_monitoring_notification_channel.email.name]
}

# Label-policy rejection storm. lost_webhook_ratio treats a rejection as a
# decision (not a lost webhook), so a parser/config regression that rejects
# EVERY queued job would otherwise page no one. Fires when >= 3 jobs were
# rejected in the last hour AND no VM was submitted in that hour: one user's
# typo amid normal traffic doesn't fire, a system-wide rejection does (the
# dogfood test-jobs matrix alone produces 3 rejections per push).
#
# PromQL because "rejections unless creations" needs the right-hand side to
# be allowed to have NO data; a threshold condition can't be met by a series
# with no points. Both inputs are existing DELTA log metrics; increase() over
# them was verified against log counts on 2026-10-28 (64 vs 66 lines / 12h).
resource "google_monitoring_alert_policy" "policy_reject_storm" {
  display_name = "Every queued job rejected by label policy (1h)"
  combiner     = "OR"
  severity     = "WARNING"

  conditions {
    display_name = ">= 3 policy rejections and 0 VM creations in 1h"
    condition_prometheus_query_language {
      query               = <<-EOT
        sum(increase(logging_googleapis_com:user_${google_logging_metric.machine_policy_reject_count.name}{monitored_resource="cloud_run_revision"}[1h])) >= 3
        unless on()
        sum(increase(logging_googleapis_com:user_${google_logging_metric.vm_creation_count.name}{monitored_resource="cloud_run_revision"}[1h])) > 0
      EOT
      duration            = "0s"
      evaluation_interval = "60s"
    }
  }

  documentation {
    content   = "Every queued job in the last hour was rejected by label policy and no VM was created. Runbook: https://github.com/rumankazi/runnerforge/blob/main/apps/web/content/docs/guides/runbooks/policy-rejections.mdx"
    mime_type = "text/markdown"
  }

  notification_channels = [google_monitoring_notification_channel.email.name]
  depends_on            = [time_sleep.wait_for_log_metrics]
}

# Job store writes failing (webhooks and reconciler). A failed write alone
# doesn't stop a job; its record is lost (the dashboard and the reconciler
# depend on it). But the slot ledger is in the same Firestore, so in an
# outage tenants' jobs wait too, or are lost if no write lands
# (slots_unavailable_rejected and slot_ledger_failing, below). An outage fails every webhook-path write, and jobs arrive
# in bursts (3+ per push for test-jobs alone), so an outage passes 3 in 15
# minutes quickly, while a one-off timeout is 1. A lone long job during an
# outage (2 writes in the window) won't fire; the reconciler covers it.
resource "google_monitoring_alert_policy" "job_store_write_failures" {
  display_name = "Job store write failures >= 3 (15m)"
  combiner     = "OR"
  severity     = "WARNING"

  conditions {
    display_name = "Job store write failures (webhooks and reconciler)"
    condition_threshold {
      filter          = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.job_store_write_failure_count.name}\" resource.type=\"cloud_run_revision\""
      comparison      = "COMPARISON_GT"
      threshold_value = 2
      duration        = "0s"

      aggregations {
        alignment_period     = "900s"
        per_series_aligner   = "ALIGN_DELTA"
        cross_series_reducer = "REDUCE_SUM"
      }
    }
  }

  documentation {
    content   = "Job store writes (webhooks and reconciler) are failing: job records go missing, and tenants' jobs may wait or be lost. Runbook: https://github.com/rumankazi/runnerforge/blob/main/apps/web/content/docs/guides/runbooks/job-store-writes.mdx"
    mime_type = "text/markdown"
  }

  notification_channels = [google_monitoring_notification_channel.email.name]
  depends_on            = [time_sleep.wait_for_log_metrics]
}

# A queued job rejected because the tenant registry couldn't be read
# (ADR-019): the instance had no cached row for the installation and the
# Firestore read failed. Admission fails closed, the job gets no record, and
# GitHub never redelivers the webhook, so each one is a job lost for good.
# Volume is tiny and every event matters: any in 15 minutes alerts. Allow-
# listed installations never read the registry, so they can't trigger it.
resource "google_monitoring_alert_policy" "registry_unavailable" {
  display_name = "Queued job rejected: registry unavailable (15m)"
  combiner     = "OR"
  severity     = "WARNING"

  conditions {
    display_name = "Admission rejections with reason registry_unavailable"
    condition_threshold {
      filter          = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.queued_rejection_count.name}\" resource.type=\"cloud_run_revision\" metric.label.outcome=\"rejected\" metric.label.reason=\"registry_unavailable\""
      comparison      = "COMPARISON_GT"
      threshold_value = 0
      # Fire on the first event. GCP rejects evaluation_missing_data on a
      # zero duration; with no data the condition simply isn't met.
      duration = "0s"

      aggregations {
        alignment_period     = "900s"
        per_series_aligner   = "ALIGN_DELTA"
        cross_series_reducer = "REDUCE_SUM"
      }
    }
  }

  # A sparse counter: close the incident once it stops, instead of leaving it
  # open for days.
  alert_strategy {
    auto_close = "1800s"
  }

  documentation {
    content   = "A queued job was rejected because the tenant registry couldn't be read; it has no record and won't start. Runbook: https://github.com/rumankazi/runnerforge/blob/main/apps/web/content/docs/guides/runbooks/registry-unavailable.mdx"
    mime_type = "text/markdown"
  }

  notification_channels = [google_monitoring_notification_channel.email.name]
  depends_on            = [time_sleep.wait_for_log_metrics]
}

# A running job's VM still sending serial output to Cloud Logging (ADR-020
# step 4): the job's output is the tenant's once it starts. Two ways it shows:
# a GCE call that failed (`failed`, from the webhook or the reconciler), or
# the reconciler finding a busy VM still logging and turning it off itself,
# which means the in_progress webhook didn't. Rare and each one matters: any
# in 15 minutes. `runner_busy` (no recorded start, but GitHub says the runner
# is on a job) is the same miss when the webhook was lost, but GitHub marks a
# runner busy before its webhook arrives, so one can be a webhook still on its
# way: it takes two. `aged` (no recorded start, not busy on GitHub: usually a
# spare) doesn't count.
resource "google_monitoring_alert_policy" "serial_logging_not_off" {
  display_name = "Serial logging not turned off (15m)"
  combiner     = "OR"
  severity     = "WARNING"

  conditions {
    display_name = "Serial logging off failed"
    condition_threshold {
      filter          = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.serial_logging_outcome_count.name}\" resource.type=\"cloud_run_revision\" metric.label.outcome=\"failed\""
      comparison      = "COMPARISON_GT"
      threshold_value = 0
      # Fire on the first event. GCP rejects evaluation_missing_data on a
      # zero duration; with no data the condition simply isn't met.
      duration = "0s"

      aggregations {
        alignment_period     = "900s"
        per_series_aligner   = "ALIGN_DELTA"
        cross_series_reducer = "REDUCE_SUM"
      }
    }
  }

  conditions {
    display_name = "Busy VM turned off by the reconciler"
    condition_threshold {
      filter          = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.serial_logging_outcome_count.name}\" resource.type=\"cloud_run_revision\" metric.label.trigger=\"reconcile\" metric.label.reason=\"busy\" metric.label.outcome=\"submitted\""
      comparison      = "COMPARISON_GT"
      threshold_value = 0
      duration        = "0s"

      aggregations {
        alignment_period     = "900s"
        per_series_aligner   = "ALIGN_DELTA"
        cross_series_reducer = "REDUCE_SUM"
      }
    }
  }

  conditions {
    display_name = "Runners busy on GitHub with no recorded start, turned off by the reconciler"
    condition_threshold {
      filter          = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.serial_logging_outcome_count.name}\" resource.type=\"cloud_run_revision\" metric.label.trigger=\"reconcile\" metric.label.reason=\"runner_busy\" metric.label.outcome=\"submitted\""
      comparison      = "COMPARISON_GT"
      threshold_value = 1
      duration        = "0s"

      aggregations {
        alignment_period     = "900s"
        per_series_aligner   = "ALIGN_DELTA"
        cross_series_reducer = "REDUCE_SUM"
      }
    }
  }

  # A sparse counter: close the incident once it stops.
  alert_strategy {
    auto_close = "1800s"
  }

  documentation {
    content   = "A running job's VM kept sending serial output to Cloud Logging after its job started. Runbook: https://github.com/rumankazi/runnerforge/blob/main/apps/web/content/docs/guides/runbooks/serial-logging.mdx"
    mime_type = "text/markdown"
  }

  notification_channels = [google_monitoring_notification_channel.email.name]
  depends_on            = [time_sleep.wait_for_log_metrics]
}

# A queued job rejected because neither the slot ledger nor the job store
# answered (ADR-020 step 5). As far as we know no record says it waits, so
# nothing starts it, and GitHub never redelivers: a lost job, like
# registry_unavailable above. Any in 15 minutes alerts. The allow-listed
# owner's jobs run without a slot instead while the pool caps are off.
resource "google_monitoring_alert_policy" "slots_unavailable_rejected" {
  display_name = "Queued job rejected: slot ledger unavailable (15m)"
  combiner     = "OR"
  severity     = "WARNING"

  conditions {
    display_name = "Rejections with reason slots_unavailable"
    condition_threshold {
      filter          = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.queued_rejection_count.name}\" resource.type=\"cloud_run_revision\" metric.label.outcome=\"rejected\" metric.label.reason=\"slots_unavailable\""
      comparison      = "COMPARISON_GT"
      threshold_value = 0
      duration        = "0s"

      aggregations {
        alignment_period     = "900s"
        per_series_aligner   = "ALIGN_DELTA"
        cross_series_reducer = "REDUCE_SUM"
      }
    }
  }

  # A sparse counter: close the incident once it stops.
  alert_strategy {
    auto_close = "1800s"
  }

  documentation {
    content   = "A queued job was rejected because neither the slot ledger nor the job store answered; it most likely won't start. Runbook: https://github.com/rumankazi/runnerforge/blob/main/apps/web/content/docs/guides/runbooks/slot-ledger.mdx"
    mime_type = "text/markdown"
  }

  notification_channels = [google_monitoring_notification_channel.email.name]
  depends_on            = [time_sleep.wait_for_log_metrics]
}

# The slot ledger isn't answering (ADR-020 step 5). Jobs aren't lost by it:
# tenants' wait for the reconciler, and the allow-listed owner's run without
# a slot while the pool caps are off. Two ways it shows: slot
# decisions with no answer (an outage, or a burst contending for the same
# documents; one or two are a slow call), and repairs that fail, which leave
# the slots of VMs that ended without a completed webhook taken. Repairs run every 5 minutes, so 2 of the 3 in the
# window. The first threshold is a guess until a 50-job burst has been
# measured in production.
resource "google_monitoring_alert_policy" "slot_ledger_failing" {
  display_name = "Slot ledger not answering (15m)"
  combiner     = "OR"
  severity     = "WARNING"

  conditions {
    display_name = ">= 3 slot decisions without an answer"
    condition_threshold {
      filter          = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.slot_decision_count.name}\" resource.type=\"cloud_run_revision\" metric.label.outcome=\"unavailable\""
      comparison      = "COMPARISON_GT"
      threshold_value = 2
      duration        = "0s"

      aggregations {
        alignment_period     = "900s"
        per_series_aligner   = "ALIGN_DELTA"
        cross_series_reducer = "REDUCE_SUM"
      }
    }
  }

  conditions {
    display_name = ">= 2 failed slot repairs"
    condition_threshold {
      filter          = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.slot_repair_failure_count.name}\" resource.type=\"cloud_run_revision\""
      comparison      = "COMPARISON_GT"
      threshold_value = 1
      duration        = "0s"

      aggregations {
        alignment_period     = "900s"
        per_series_aligner   = "ALIGN_DELTA"
        cross_series_reducer = "REDUCE_SUM"
      }
    }
  }

  # A sparse counter: close the incident once it stops.
  alert_strategy {
    auto_close = "1800s"
  }

  documentation {
    content   = "The slot ledger is failing: tenants' jobs wait, and slots of ended VMs may stay taken. Runbook: https://github.com/rumankazi/runnerforge/blob/main/apps/web/content/docs/guides/runbooks/slot-ledger.mdx"
    mime_type = "text/markdown"
  }

  notification_channels = [google_monitoring_notification_channel.email.name]
  depends_on            = [time_sleep.wait_for_log_metrics]
}

# VMs made around the slot ledger (ADR-020 step 5): repairs keep finding VMs
# nobody holds a slot for, so limits can be exceeded. One run is a job started
# while the ledger was down, and its VM is held from then on. At least 3 runs
# in 20 minutes means new ones keep coming: the allow-listed owner's jobs
# starting while slot decisions fail but repairs work, or a revision older than
# 0.30.0 taking traffic. NOT a rollback to 0.30.0-0.31.1: those take slots
# without enforcing limits, so their VMs are held and nothing alerts.
resource "google_monitoring_alert_policy" "slot_vms_unheld" {
  display_name = "VMs running without a slot (20m)"
  combiner     = "OR"
  severity     = "WARNING"

  conditions {
    display_name = ">= 3 repairs that adopted a VM"
    condition_threshold {
      filter          = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.slot_adoption_run_count.name}\" resource.type=\"cloud_run_revision\""
      comparison      = "COMPARISON_GT"
      threshold_value = 2
      duration        = "0s"

      aggregations {
        alignment_period     = "1200s"
        per_series_aligner   = "ALIGN_DELTA"
        cross_series_reducer = "REDUCE_SUM"
      }
    }
  }

  # A sparse counter: close the incident once it stops.
  alert_strategy {
    auto_close = "1800s"
  }

  documentation {
    content   = "The reconciler keeps finding runner VMs that hold no slot, so limits may be exceeded. Runbook: https://github.com/rumankazi/runnerforge/blob/main/apps/web/content/docs/guides/runbooks/slot-ledger.mdx"
    mime_type = "text/markdown"
  }

  notification_channels = [google_monitoring_notification_channel.email.name]
  depends_on            = [time_sleep.wait_for_log_metrics]
}
