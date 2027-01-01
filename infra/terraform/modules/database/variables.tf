variable "name" {
  type = string
}

variable "subnet_ids" {
  description = "Private subnets in at least two availability zones."
  type        = list(string)
}

variable "security_group_id" {
  type = string
}

variable "db_name" {
  type    = string
  default = "offerkavach"
}

variable "master_username" {
  type    = string
  default = "offerkavach"
}

variable "engine_major_version" {
  description = "PostgreSQL major version. Minor versions are applied automatically in the maintenance window."
  type        = string
  default     = "17"
}

variable "allow_major_version_upgrade" {
  description = "Must be true in the same apply that raises engine_major_version. Leave false otherwise, so a major upgrade cannot happen by accident."
  type        = bool
  default     = false
}

variable "instance_class" {
  type    = string
  default = "db.t4g.micro"
}

variable "allocated_storage" {
  description = "Initial storage in GiB."
  type        = number
  default     = 20
}

variable "max_allocated_storage" {
  description = "Storage autoscaling ceiling in GiB."
  type        = number
  default     = 100
}

variable "multi_az" {
  description = "Standby in a second AZ. Roughly doubles the database cost."
  type        = bool
  default     = false
}

variable "backup_retention_days" {
  type    = number
  default = 7

  validation {
    condition     = var.backup_retention_days >= 1
    error_message = "Automated backups must stay on (at least 1 day)."
  }
}

variable "deletion_protection" {
  type    = bool
  default = true
}

variable "skip_final_snapshot" {
  description = "Only set to true for a throwaway environment."
  type        = bool
  default     = false
}

variable "apply_immediately" {
  type    = bool
  default = false
}
