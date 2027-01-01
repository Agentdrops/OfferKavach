variable "name" {
  description = "Prefix for role names."
  type        = string
}

variable "queue_arn" {
  type = string
}

variable "bucket_arn" {
  type = string
}

variable "ses_identity_arn" {
  type = string
}

variable "ses_configuration_set_arn" {
  type = string
}

variable "email_from_address" {
  description = "The only From address the worker may send as (address only, no display name)."
  type        = string
}

variable "api_secret_arns" {
  description = "Secrets the API and migration tasks receive at start."
  type        = list(string)
}

variable "seed_secret_arns" {
  description = "Secrets the run-once seed task receives at start: the database login and the first officer's password, nothing else."
  type        = list(string)
}

variable "worker_secret_arns" {
  description = "Secrets the worker task receives at start."
  type        = list(string)
}

variable "api_s3_write" {
  description = "Let the API store objects (uploaded sheets). When false the API can only read."
  type        = bool
  default     = true
}

variable "worker_can_enqueue" {
  description = "Let the worker send jobs to the queue as well as consume them."
  type        = bool
  default     = false
}

variable "enable_bedrock" {
  description = "Let the worker invoke models on Amazon Bedrock."
  type        = bool
  default     = false
}

variable "bedrock_resource_arns" {
  description = "Models and inference profiles the worker may invoke when enable_bedrock is true. Empty means Anthropic models only."
  type        = list(string)
  default     = []
}
