output "execution_role_arns" {
  description = "Map of service (api, worker, frontend, seed) to its task execution role ARN."
  value       = { for k, r in aws_iam_role.execution : k => r.arn }
}

output "task_role_arns" {
  description = "Map of service (api, worker, frontend, seed) to its task role ARN."
  value = {
    api      = aws_iam_role.api.arn
    worker   = aws_iam_role.worker.arn
    frontend = aws_iam_role.frontend.arn
    seed     = aws_iam_role.seed.arn
  }
}
