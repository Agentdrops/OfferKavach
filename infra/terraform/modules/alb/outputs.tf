output "dns_name" {
  value = aws_lb.this.dns_name
}

output "zone_id" {
  description = "Hosted zone id of the load balancer, for a Route 53 alias record."
  value       = aws_lb.this.zone_id
}

output "arn" {
  value = aws_lb.this.arn
}

output "frontend_target_group_arn" {
  value = aws_lb_target_group.frontend.arn
}

output "api_target_group_arn" {
  value = aws_lb_target_group.api.arn
}

output "https_listener_arn" {
  description = "Services that register with a target group depend on this so the listener exists first."
  value       = aws_lb_listener.https.arn
}

output "api_listener_rule_arn" {
  value = aws_lb_listener_rule.api_public_paths.arn
}
