variable "name" {
  description = "Prefix for resource names."
  type        = string
}

variable "subnet_ids" {
  description = "Subnets the tasks run in."
  type        = list(string)
}

variable "assign_public_ip" {
  description = "Give tasks a public IP. Needed only when the subnets have no NAT gateway."
  type        = bool
  default     = false
}

variable "security_group_ids" {
  description = "Security group per service."
  type = object({
    api      = string
    worker   = string
    frontend = string
  })
}

variable "execution_role_arns" {
  description = "Task execution role per service, plus one for the run-once seed task."
  type = object({
    api      = string
    worker   = string
    frontend = string
    seed     = string
  })
}

variable "task_role_arns" {
  description = "Task role per service, plus one for the run-once seed task."
  type = object({
    api      = string
    worker   = string
    frontend = string
    seed     = string
  })
}

variable "backend_image" {
  description = "Full image reference for the API, worker and migration task (repository:tag)."
  type        = string
}

variable "frontend_image" {
  description = "Full image reference for the frontend (repository:tag)."
  type        = string
}

variable "cpu_architecture" {
  description = "ARM64 (Graviton, cheaper) or X86_64. Must match the platform the images were built for."
  type        = string
  default     = "ARM64"

  validation {
    condition     = contains(["ARM64", "X86_64"], var.cpu_architecture)
    error_message = "cpu_architecture must be ARM64 or X86_64."
  }
}

variable "backend_environment" {
  description = "Plain environment variables shared by the API, worker, migration and seed tasks."
  type        = map(string)
}

variable "api_secrets" {
  description = "Map of environment variable name to Secrets Manager valueFrom for the API and migration task."
  type        = map(string)
}

variable "worker_secrets" {
  description = "Map of environment variable name to Secrets Manager valueFrom for the worker."
  type        = map(string)
}

variable "seed_secrets" {
  description = "Map of environment variable name to Secrets Manager valueFrom for the seed task: the database login and SEED_PASSWORD."
  type        = map(string)
}

variable "frontend_environment" {
  description = "Extra plain environment variables for the frontend. API_BASE_URL is set by this module."
  type        = map(string)
  default     = {}
}

variable "api_port" {
  type    = number
  default = 8000
}

variable "frontend_port" {
  type    = number
  default = 3000
}

variable "api_target_group_arn" {
  type = string
}

variable "frontend_target_group_arn" {
  type = string
}

variable "api_request_timeout_seconds" {
  description = "Longest a single frontend-to-API request may take (Service Connect default is 15)."
  type        = number
  default     = 60
}

variable "sizes" {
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

variable "counts" {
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
      for c in values(var.counts) :
      floor(c.min) == c.min && floor(c.max) == c.max && c.min >= 0 && c.max >= c.min
    ])
    error_message = "Each service in counts needs whole numbers with 0 <= min <= max."
  }
}

variable "cpu_target_percent" {
  description = "Average CPU the API and frontend services are scaled to hold."
  type        = number
  default     = 60
}

variable "queue_name" {
  description = "SQS queue whose depth drives worker scaling."
  type        = string
}

variable "worker_scale_out_threshold" {
  description = "Waiting jobs (visible messages) at which a worker is added."
  type        = number
  default     = 1
}

variable "worker_scale_in_idle_minutes" {
  description = "Minutes the queue must be completely empty (nothing waiting, nothing in progress) before workers are removed."
  type        = number
  default     = 10
}

variable "log_retention_days" {
  type    = number
  default = 30
}

variable "container_insights" {
  description = "CloudWatch Container Insights (extra cost per task)."
  type        = bool
  default     = false
}
