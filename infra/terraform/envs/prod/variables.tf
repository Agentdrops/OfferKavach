# ---------- basics ----------

variable "project" {
  description = "Short project name used as a prefix for every resource."
  type        = string
  default     = "offerkavach"
}

variable "environment" {
  type    = string
  default = "prod"
}

variable "aws_region" {
  type    = string
  default = "ap-south-1"
}

variable "extra_tags" {
  description = "Tags added to every resource."
  type        = map(string)
  default     = {}
}

# ---------- network ----------

variable "vpc_cidr" {
  type    = string
  default = "10.20.0.0/16"
}

variable "nat_mode" {
  description = "single (default), per_az, or none. See docs/deploy.md for what each costs."
  type        = string
  default     = "single"
}

# ---------- public address ----------

variable "app_domain_name" {
  description = "Host name users open, for example app.example.com. You point it at the load balancer yourself."
  type        = string
}

variable "certificate_arn" {
  description = "ARN of an issued ACM certificate for app_domain_name, in the same region as the load balancer."
  type        = string
}

variable "alb_deletion_protection" {
  type    = bool
  default = true
}

# ---------- images ----------

variable "backend_image_tag" {
  description = "Tag of the backend image in ECR to run (for example a git SHA)."
  type        = string
}

variable "frontend_image_tag" {
  description = "Tag of the frontend image in ECR to run."
  type        = string
}

variable "cpu_architecture" {
  description = "ARM64 or X86_64. Must match the platform the images are built for."
  type        = string
  default     = "ARM64"
}

variable "ecr_image_tag_mutability" {
  type    = string
  default = "IMMUTABLE"
}

# ---------- application settings ----------

variable "agent_model" {
  description = "Value of AGENT_MODEL. Use a bedrock model id here together with enable_bedrock = true to run on Bedrock."
  type        = string
  default     = "anthropic:claude-sonnet-5-6"
}

variable "web_provider" {
  description = "Value of WEB_PROVIDER."
  type        = string
  default     = "contextdev"
}

variable "enable_bedrock" {
  description = "Allow the worker to invoke Anthropic models on Amazon Bedrock."
  type        = bool
  default     = false
}

variable "bedrock_resource_arns" {
  description = "Override the Bedrock models and inference profiles the worker may invoke. Empty means Anthropic models only."
  type        = list(string)
  default     = []
}

variable "inject_model_api_key" {
  description = "Pass the model API key secret to the worker as ANTHROPIC_API_KEY. Set to false when the model runs on Bedrock only."
  type        = bool
  default     = true
}

variable "api_s3_write" {
  description = "Let the API write to the bucket (it stores uploaded sheets). False makes the API read-only on S3."
  type        = bool
  default     = true
}

variable "worker_can_enqueue" {
  description = "Let the worker add jobs to the queue."
  type        = bool
  default     = false
}

variable "backend_extra_environment" {
  description = "Extra plain (non-secret) environment variables for the API, worker, migration and seed tasks. It cannot replace a variable that Terraform sets itself (local.managed_backend_environment in main.tf), such as SQS_VISIBILITY_TIMEOUT_SECONDS: change the matching Terraform variable instead."
  type        = map(string)
  default     = {}

  # A second SQS_VISIBILITY_TIMEOUT_SECONDS, SQS_QUEUE_URL or DB_HOST here would make the tasks
  # disagree with the queue, bucket or database that Terraform built.
  validation {
    condition = length(setintersection(
      keys(var.backend_extra_environment),
      keys(local.managed_backend_environment),
    )) == 0
    error_message = "backend_extra_environment must not set a variable that Terraform manages: ${join(", ", sort(keys(local.managed_backend_environment)))}. Change the matching Terraform variable instead (for example queue_visibility_timeout_seconds)."
  }

  # These reach the tasks as secrets. The same name as a plain variable would make the task
  # definition invalid, and would put a secret's value in the Terraform state and the console.
  validation {
    condition = length(setintersection(
      keys(var.backend_extra_environment),
      local.secret_environment_names,
    )) == 0
    error_message = "backend_extra_environment must not set a variable that is delivered as a secret: ${join(", ", local.secret_environment_names)}. Put the value in its Secrets Manager secret instead (docs/deploy.md, step 4)."
  }
}

variable "frontend_extra_environment" {
  description = "Extra plain (non-secret) environment variables for the frontend."
  type        = map(string)
  default     = {}
}

variable "frontend_health_check_path" {
  description = "Path the load balancer checks on the frontend. Must answer 2xx or 3xx without a login."
  type        = string
  default     = "/login"
}

# ---------- email ----------

variable "ses_domain" {
  description = "Domain verified in SES and used to send email, for example example.com."
  type        = string
}

variable "email_from" {
  description = "From address for outgoing email. Must be on ses_domain."
  type        = string

  validation {
    condition     = can(regex("^[^@\\s<>]+@[^@\\s<>]+$", var.email_from))
    error_message = "email_from must be a plain address such as alerts@example.com (no display name)."
  }

  # SES only sends for the verified identity (ses_domain covers its subdomains too), and the worker's
  # IAM policy is tied to that identity, so any other domain would deploy and then fail every send.
  validation {
    condition = anytrue([
      endswith(lower(var.email_from), "@${lower(var.ses_domain)}"),
      endswith(lower(var.email_from), ".${lower(var.ses_domain)}"),
    ])
    error_message = "email_from must be an address on ses_domain (or one of its subdomains), for example alerts@<ses_domain>."
  }
}

variable "ses_mail_from_subdomain" {
  description = "Optional custom MAIL FROM label (for example \"bounce\"). Empty uses the SES default."
  type        = string
  default     = ""
}

# ---------- database ----------

variable "db_engine_major_version" {
  description = "PostgreSQL major version. Raising it is a major upgrade: set db_allow_major_version_upgrade = true for that apply and take a snapshot first."
  type        = string
  default     = "17"

  # The database module builds the parameter group family from it ("postgres17"). RDS has no
  # family such as "postgres17.4", so a full version would fail at apply time.
  validation {
    condition     = can(regex("^[1-9][0-9]*$", var.db_engine_major_version))
    error_message = "db_engine_major_version must be the major version only, for example \"17\" (not \"17.4\"). RDS applies minor versions itself."
  }
}

variable "db_allow_major_version_upgrade" {
  description = "Allow the apply that changes db_engine_major_version. RDS rejects the change while this is false."
  type        = bool
  default     = false
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.micro"
}

variable "db_allocated_storage" {
  type    = number
  default = 20
}

variable "db_multi_az" {
  type    = bool
  default = false
}

variable "db_backup_retention_days" {
  type    = number
  default = 7
}

variable "db_deletion_protection" {
  type    = bool
  default = true
}

# ---------- queue ----------

variable "queue_visibility_timeout_seconds" {
  description = "How long a received job stays hidden from other workers, in seconds (600 to 43200). Must be longer than the slowest investigation. Also passed to the backend as SQS_VISIBILITY_TIMEOUT_SECONDS, so the queue and the worker always agree."
  type        = number
  default     = 900

  # The worker holds an investigation for this value minus 60 seconds. If the job comes back
  # sooner than an investigation takes, a second worker starts the same investigation. Nothing
  # in the worker cuts an investigation short and one can take several minutes, so 600 is the
  # floor: it leaves 9 minutes for the run.
  validation {
    condition = (
      floor(var.queue_visibility_timeout_seconds) == var.queue_visibility_timeout_seconds
      && var.queue_visibility_timeout_seconds >= 600
      && var.queue_visibility_timeout_seconds <= 43200
    )
    error_message = "queue_visibility_timeout_seconds must be a whole number from 600 to 43200. Below 600 a job can return to the queue while its investigation is still running, and a second worker would start it again. 43200 (12 hours) is the SQS maximum."
  }
}

variable "queue_max_receive_count" {
  description = "Deliveries before SQS moves a job to the dead-letter queue. Must stay above the worker's own attempt limit (offerkavach.worker.loop.MAX_ATTEMPTS, currently 4), or failed alerts are never marked failed."
  type        = number
  default     = 5

  validation {
    condition = (
      floor(var.queue_max_receive_count) == var.queue_max_receive_count
      && var.queue_max_receive_count >= 5
      && var.queue_max_receive_count <= 1000
    )
    error_message = "queue_max_receive_count must be a whole number from 5 to 1000: the worker needs its fourth delivery to mark an alert failed before SQS moves the job to the dead-letter queue."
  }
}

# ---------- compute ----------

variable "task_sizes" {
  description = "Fargate CPU units and memory (MiB) per task."
  type = object({
    api      = object({ cpu = number, memory = number })
    worker   = object({ cpu = number, memory = number })
    frontend = object({ cpu = number, memory = number })
    migrate  = object({ cpu = number, memory = number })
  })
  default = {
    api      = { cpu = 512, memory = 1024 }
    worker   = { cpu = 1024, memory = 2048 }
    frontend = { cpu = 256, memory = 512 }
    migrate  = { cpu = 256, memory = 512 }
  }
}

variable "task_counts" {
  description = "Minimum and maximum number of tasks per service."
  type = object({
    api      = object({ min = number, max = number })
    worker   = object({ min = number, max = number })
    frontend = object({ min = number, max = number })
  })
  default = {
    api      = { min = 1, max = 3 }
    worker   = { min = 1, max = 3 }
    frontend = { min = 1, max = 3 }
  }

  validation {
    condition = alltrue([
      for c in values(var.task_counts) :
      floor(c.min) == c.min && floor(c.max) == c.max && c.min >= 0 && c.max >= c.min
    ])
    error_message = "Each service in task_counts needs whole numbers with 0 <= min <= max."
  }
}

variable "log_retention_days" {
  type    = number
  default = 30
}

variable "container_insights" {
  type    = bool
  default = false
}

# ---------- alarms ----------

variable "alarm_email" {
  description = "Address that receives alarm emails (dead-letter queue, stuck jobs). Empty creates the topic without a subscriber."
  type        = string
  default     = ""
}
