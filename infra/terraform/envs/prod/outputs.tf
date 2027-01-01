output "app_url" {
  value = local.public_url
}

output "alb_dns_name" {
  description = "Point app_domain_name at this (CNAME, or a Route 53 alias using alb_zone_id)."
  value       = module.alb.dns_name
}

output "alb_zone_id" {
  value = module.alb.zone_id
}

output "webhook_base_url" {
  description = "Base URL the web data provider posts webhooks to."
  value       = "${local.public_url}/api/v1/webhooks"
}

output "ecr_repository_urls" {
  value = module.ecr.repository_urls
}

output "queue_url" {
  value = module.queue.queue_url
}

output "dead_letter_queue_url" {
  value = module.queue.dlq_url
}

output "bucket_name" {
  value = module.storage.bucket_name
}

output "database_address" {
  value = module.database.address
}

output "database_secret_arn" {
  description = "Secret that RDS manages for the master user (JSON with username and password)."
  value       = module.database.master_user_secret_arn
}

output "secret_names" {
  description = "Secrets whose values you set by hand: the app secrets before the first full apply, seed-password before creating the first officer."
  value       = module.secrets.names
}

output "ses_dns_records" {
  description = "Records to add to the DNS zone of ses_domain."
  value = {
    dkim      = module.email.dkim_records
    mail_from = module.email.mail_from_records
    dmarc     = module.email.dmarc_record
  }
}

output "ses_configuration_set" {
  value = module.email.configuration_set_name
}

output "nat_public_ips" {
  description = "Outbound IPs of the tasks (empty when nat_mode = none). Useful for provider allow-lists."
  value       = module.network.nat_public_ips
}

output "ecs_cluster_name" {
  value = module.ecs.cluster_name
}

output "ecs_service_names" {
  value = module.ecs.service_names
}

output "log_group_names" {
  value = module.ecs.log_group_names
}

output "alarm_topic_arn" {
  value = aws_sns_topic.alarms.arn
}

output "migrate_task_definition" {
  value = module.ecs.migrate_task_definition_family
}

output "seed_task_definition" {
  description = "Run-once task that creates the first officer. Its password comes from the seed-password secret."
  value       = module.ecs.seed_task_definition_family
}

output "run_task_network_configuration" {
  description = "Value for `aws ecs run-task --network-configuration` when running the migration or seed task."
  value = format(
    "awsvpcConfiguration={subnets=[%s],securityGroups=[%s],assignPublicIp=%s}",
    join(",", module.network.app_subnet_ids),
    module.security_groups.api_id,
    module.network.app_assign_public_ip ? "ENABLED" : "DISABLED",
  )
}
