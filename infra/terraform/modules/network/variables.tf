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
  description = "Number of availability zones to spread subnets over (2 to 8)."
  type        = number
  default     = 2

  # At least 2: the load balancer and the database subnet group both need two zones.
  # At most 8: the VPC is split into 16 blocks, 8 for public and 8 for private subnets.
  validation {
    condition     = floor(var.az_count) == var.az_count && var.az_count >= 2 && var.az_count <= 8
    error_message = "az_count must be a whole number from 2 to 8."
  }

  # Regions differ: many have three zones, and an account may see fewer. Asking for more than
  # exist would otherwise fail later with an unclear "slice" error.
  validation {
    condition     = var.az_count <= length(data.aws_availability_zones.available.names)
    error_message = "az_count is ${var.az_count}, but this region has only ${length(data.aws_availability_zones.available.names)} available zones for this account."
  }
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
