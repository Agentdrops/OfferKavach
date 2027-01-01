output "cluster_name" {
  value = aws_ecs_cluster.this.name
}

output "cluster_arn" {
  value = aws_ecs_cluster.this.arn
}

output "service_names" {
  value = {
    api      = aws_ecs_service.api.name
    worker   = aws_ecs_service.worker.name
    frontend = aws_ecs_service.frontend.name
  }
}

output "migrate_task_definition_family" {
  description = "Pass to `aws ecs run-task --task-definition`; the family name resolves to the latest revision."
  value       = aws_ecs_task_definition.migrate.family
}

output "seed_task_definition_family" {
  description = "Pass to `aws ecs run-task --task-definition` to create the first officer."
  value       = aws_ecs_task_definition.seed.family
}

output "log_group_names" {
  value = { for k, g in aws_cloudwatch_log_group.this : k => g.name }
}

output "api_internal_url" {
  description = "URL of the API from inside the cluster (Service Connect)."
  value       = "http://api:${var.api_port}"
}
