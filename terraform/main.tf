# Terraform Infrastructure Manager Configuration for svc-04-runbook-ai
# Enforces Pattern 1B Direct Cloud Run IAP (zero allUsers), CMEK-ready GCS 90-day TTL,
# and single-region co-location in asia-southeast1 (WAF-01..06, SAIF-MST).

terraform {
  required_version = ">= 1.6.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

variable "project_id" {
  type    = string
  default = "ai-sdlc-demo-517710"
}

variable "region" {
  type    = string
  default = "asia-southeast1"
}

variable "environment" {
  type    = string
  default = "nonprod"
}

variable "image_digest" {
  type        = string
  description = "SHA-256 pinned container image digest built by Cloud Build SLSA L3."
}

variable "kms_key_name" {
  type        = string
  default     = ""
  description = "Optional Cloud KMS CMEK key resource ID for GCS and Cloud SQL."
}

locals {
  common_labels = {
    env         = var.environment
    service     = "svc-04-runbook-ai"
    owner       = "group-demo-04"
    cost_center = "reliability-eng"
  }
}

resource "google_service_account" "runbook_proxy" {
  project      = var.project_id
  account_id   = "sa-04-runbook-${var.environment}"
  display_name = "Least-Privilege SA for svc-04-runbook-ai (${var.environment})"
}

resource "google_storage_bucket" "excel_staging" {
  project                     = var.project_id
  name                        = "${var.project_id}-svc-04-runbook-excel-${var.environment}"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  labels                      = local.common_labels

  lifecycle_rule {
    condition {
      age = 90
    }
    action {
      type = "Delete"
    }
  }
}

resource "google_cloud_run_v2_service" "runbook_ai" {
  project     = var.project_id
  name        = "svc-04-runbook-ai-${var.environment}"
  location    = var.region
  ingress     = "INGRESS_TRAFFIC_ALL"
  iap_enabled = true
  labels      = local.common_labels

  template {
    service_account = google_service_account.runbook_proxy.email
    scaling {
      min_instance_count = var.environment == "prod" ? 1 : 0
      max_instance_count = var.environment == "prod" ? 10 : 5
    }
    containers {
      image = var.image_digest
      resources {
        limits = {
          cpu    = "1"
          memory = "1Gi"
        }
        startup_cpu_boost = true
      }
      startup_probe {
        http_get {
          path = "/healthz"
        }
      }
      liveness_probe {
        http_get {
          path = "/health"
        }
      }
    }
  }
}
