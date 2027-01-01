variable "name_prefix" {
  description = "Secrets are named <name_prefix>/<key>."
  type        = string
}

variable "secrets" {
  description = "Map of secret key to description. Terraform creates the entries only; values are set outside Terraform."
  type        = map(string)
}

variable "recovery_window_days" {
  description = "Days a deleted secret can still be restored."
  type        = number
  default     = 7
}
