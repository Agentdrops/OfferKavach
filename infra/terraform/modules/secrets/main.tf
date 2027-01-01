# Empty containers. Values are written with `aws secretsmanager put-secret-value` (see docs/deploy.md)
# so that no secret value is ever stored in Terraform state or in the repository.
resource "aws_secretsmanager_secret" "this" {
  for_each = var.secrets

  name                    = "${var.name_prefix}/${each.key}"
  description             = each.value
  recovery_window_in_days = var.recovery_window_days
}
