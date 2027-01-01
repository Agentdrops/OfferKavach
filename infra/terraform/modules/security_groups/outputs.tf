output "alb_id" {
  value = aws_security_group.alb.id
}

output "frontend_id" {
  value = aws_security_group.frontend.id
}

output "api_id" {
  value = aws_security_group.api.id
}

output "worker_id" {
  value = aws_security_group.worker.id
}

output "db_id" {
  value = aws_security_group.db.id
}
