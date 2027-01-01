variable "name" {
  description = "Prefix for resource names, for example offerkavach-prod."
  type        = string
}

variable "vpc_cidr" {
  description = "CIDR block of the VPC. Must be a /16 to /20 so that it can hold the /4-split subnets."
  type        = string
  default     = "10.20.0.0/16"
}

variable "az_count" {
  description = "Number of availability zones to spread subnets over."
  type        = number
  default     = 2
}

variable "nat_mode" {
  description = <<-EOT
    How tasks in the application subnets reach the internet.
    single: one NAT gateway shared by all private subnets (default; an AZ outage of that zone cuts outbound traffic).
    per_az: one NAT gateway per AZ (most resilient, costs one gateway per AZ).
    none:   no NAT gateway. ECS tasks then run in the public subnets with public IPs and closed security groups.
  EOT
  type        = string
  default     = "single"

  validation {
    condition     = contains(["single", "per_az", "none"], var.nat_mode)
    error_message = "nat_mode must be single, per_az or none."
  }
}
