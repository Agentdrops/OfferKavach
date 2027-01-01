output "vpc_id" {
  value = aws_vpc.this.id
}

output "public_subnet_ids" {
  value = aws_subnet.public[*].id
}

output "private_subnet_ids" {
  description = "Subnets for the database. They have a route to the internet only when a NAT gateway exists."
  value       = aws_subnet.private[*].id
}

output "app_subnet_ids" {
  description = "Subnets for ECS tasks: private when a NAT gateway exists, public otherwise."
  value       = var.nat_mode == "none" ? aws_subnet.public[*].id : aws_subnet.private[*].id
}

output "app_assign_public_ip" {
  description = "True when tasks need a public IP to reach the internet (nat_mode = none)."
  value       = var.nat_mode == "none"
}

output "nat_public_ips" {
  description = "Outbound IP addresses of the NAT gateways (empty when nat_mode = none)."
  value       = aws_eip.nat[*].public_ip
}
