variable "bucket_name" {
  description = "Globally unique bucket name."
  type        = string
}

variable "noncurrent_version_expiry_days" {
  description = "Days to keep overwritten or deleted object versions."
  type        = number
  default     = 90
}

variable "force_destroy" {
  description = "Allow Terraform to delete a bucket that still holds objects. Keep false in production."
  type        = bool
  default     = false
}
