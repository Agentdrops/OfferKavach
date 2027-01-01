data "aws_caller_identity" "current" {}

locals {
  name       = "${var.project}-${var.environment}"
  public_url = "https://${var.app_domain_name}"

  api_port      = 8000
  frontend_port = 3000

  # Plain settings for offerkavach/config.py that Terraform owns. Each one either has its own
  # variable or must match a resource built here, so backend_extra_environment may not set them.
  managed_backend_environment = {
    ENV                 = "prod"
    PUBLIC_API_BASE_URL = local.public_url
    CORS_ORIGINS        = local.public_url
    WEB_PROVIDER        = var.web_provider
    QUEUE_BACKEND       = "sqs"
    SQS_QUEUE_URL       = module.queue.queue_url
    # The worker asks for this on every receive, so it must be the queue's own value.
    SQS_VISIBILITY_TIMEOUT_SECONDS = tostring(var.queue_visibility_timeout_seconds)
    EMAIL_BACKEND                  = "ses"
    EMAIL_FROM                     = var.email_from
    STORAGE_BACKEND                = "s3"
    S3_BUCKET                      = module.storage.bucket_name
    AWS_REGION                     = var.aws_region
    AWS_DEFAULT_REGION             = var.aws_region
    AGENT_MODEL                    = var.agent_model
    AGENT_CHECKPOINTER             = "postgres"
    # The image entrypoint builds DATABASE_URL from these plus DB_USER and DB_PASSWORD.
    DB_HOST    = module.database.address
    DB_PORT    = tostring(module.database.port)
    DB_NAME    = module.database.db_name
    DB_SSLMODE = "require"
  }

  # The managed values come last, so they win. The validation on backend_extra_environment already
  # rejects a clash; the order makes sure a clash could never reach a task anyway.
  backend_environment = merge(var.backend_extra_environment, local.managed_backend_environment)

  db_secret_arn = module.database.master_user_secret_arn

  # Every name a task receives as a secret. A plain variable of the same name in
  # backend_extra_environment would put the name in both `environment` and `secrets` of a
  # container, which ECS refuses, so variables.tf rejects these names there.
  secret_environment_names = [
    "ANTHROPIC_API_KEY",
    "CONTEXTDEV_API_KEY",
    "DB_PASSWORD",
    "DB_USER",
    "JWT_SECRET",
    "SEED_PASSWORD",
  ]

  # name of the environment variable => Secrets Manager reference
  shared_secrets = {
    DB_USER     = "${local.db_secret_arn}:username::"
    DB_PASSWORD = "${local.db_secret_arn}:password::"
    # Both verify or register provider webhooks.
    CONTEXTDEV_API_KEY = module.secrets.arns["contextdev-api-key"]
  }

  # Only the API issues and checks login tokens.
  api_secrets = merge(local.shared_secrets, {
    JWT_SECRET = module.secrets.arns["jwt-secret"]
  })

  # The run-once seed task (docs/deploy.md, step 8) only writes to the database, so it gets the
  # database login and the officer's first password and nothing else. Its command can be replaced
  # in `aws ecs run-task`, so anything given here is readable by whoever may run it.
  seed_secrets = {
    DB_USER       = "${local.db_secret_arn}:username::"
    DB_PASSWORD   = "${local.db_secret_arn}:password::"
    SEED_PASSWORD = module.secrets.arns["seed-password"]
  }

  # Only the worker calls the model.
  worker_secrets = merge(
    local.shared_secrets,
    var.inject_model_api_key ? { ANTHROPIC_API_KEY = module.secrets.arns["model-api-key"] } : {},
  )
}

module "network" {
  source = "../../modules/network"

  name     = local.name
  vpc_cidr = var.vpc_cidr
  nat_mode = var.nat_mode
}

module "security_groups" {
  source = "../../modules/security_groups"

  name          = local.name
  vpc_id        = module.network.vpc_id
  api_port      = local.api_port
  frontend_port = local.frontend_port
}

module "ecr" {
  source = "../../modules/ecr"

  name                 = var.project
  image_tag_mutability = var.ecr_image_tag_mutability
}

module "alb" {
  source = "../../modules/alb"

  name                       = local.name
  vpc_id                     = module.network.vpc_id
  subnet_ids                 = module.network.public_subnet_ids
  security_group_id          = module.security_groups.alb_id
  certificate_arn            = var.certificate_arn
  api_port                   = local.api_port
  frontend_port              = local.frontend_port
  frontend_health_check_path = var.frontend_health_check_path
  deletion_protection        = var.alb_deletion_protection
}

module "database" {
  source = "../../modules/database"

  name                        = local.name
  subnet_ids                  = module.network.private_subnet_ids
  security_group_id           = module.security_groups.db_id
  engine_major_version        = var.db_engine_major_version
  allow_major_version_upgrade = var.db_allow_major_version_upgrade
  instance_class              = var.db_instance_class
  allocated_storage           = var.db_allocated_storage
  multi_az                    = var.db_multi_az
  backup_retention_days       = var.db_backup_retention_days
  deletion_protection         = var.db_deletion_protection
}

resource "aws_sns_topic" "alarms" {
  name = "${local.name}-alarms"
}

resource "aws_sns_topic_subscription" "alarm_email" {
  count = var.alarm_email == "" ? 0 : 1

  topic_arn = aws_sns_topic.alarms.arn
  protocol  = "email"
  endpoint  = var.alarm_email
}

module "queue" {
  source = "../../modules/queue"

  name                       = "${local.name}-jobs"
  visibility_timeout_seconds = var.queue_visibility_timeout_seconds
  max_receive_count          = var.queue_max_receive_count
  alarm_actions              = [aws_sns_topic.alarms.arn]
}

module "storage" {
  source = "../../modules/storage"

  # The account id makes the name globally unique without a random suffix.
  bucket_name = "${local.name}-data-${data.aws_caller_identity.current.account_id}"
}

module "email" {
  source = "../../modules/email"

  name                = local.name
  domain              = var.ses_domain
  mail_from_subdomain = var.ses_mail_from_subdomain
}

module "secrets" {
  source = "../../modules/secrets"

  name_prefix = local.name
  secrets = {
    "jwt-secret"         = "Signing key for officer login tokens (JWT_SECRET)"
    "contextdev-api-key" = "API key of the web data provider (CONTEXTDEV_API_KEY)"
    "model-api-key"      = "API key of the model provider (ANTHROPIC_API_KEY)"
    "seed-password"      = "First password of the first officer, read only by the seed task (SEED_PASSWORD). Overwrite after the first sign-in"
  }
}

module "iam" {
  source = "../../modules/iam"

  name                      = local.name
  queue_arn                 = module.queue.queue_arn
  bucket_arn                = module.storage.bucket_arn
  ses_identity_arn          = module.email.identity_arn
  ses_configuration_set_arn = module.email.configuration_set_arn
  email_from_address        = var.email_from
  api_s3_write              = var.api_s3_write
  worker_can_enqueue        = var.worker_can_enqueue
  enable_bedrock            = var.enable_bedrock
  bedrock_resource_arns     = var.bedrock_resource_arns

  api_secret_arns = [
    local.db_secret_arn,
    module.secrets.arns["jwt-secret"],
    module.secrets.arns["contextdev-api-key"],
  ]
  seed_secret_arns = [
    local.db_secret_arn,
    module.secrets.arns["seed-password"],
  ]
  worker_secret_arns = concat(
    [
      local.db_secret_arn,
      module.secrets.arns["contextdev-api-key"],
    ],
    var.inject_model_api_key ? [module.secrets.arns["model-api-key"]] : [],
  )
}

module "ecs" {
  source = "../../modules/ecs"

  name             = local.name
  subnet_ids       = module.network.app_subnet_ids
  assign_public_ip = module.network.app_assign_public_ip

  security_group_ids = {
    api      = module.security_groups.api_id
    worker   = module.security_groups.worker_id
    frontend = module.security_groups.frontend_id
  }
  execution_role_arns = module.iam.execution_role_arns
  task_role_arns      = module.iam.task_role_arns

  backend_image    = "${module.ecr.repository_urls["backend"]}:${var.backend_image_tag}"
  frontend_image   = "${module.ecr.repository_urls["frontend"]}:${var.frontend_image_tag}"
  cpu_architecture = var.cpu_architecture

  backend_environment  = local.backend_environment
  api_secrets          = local.api_secrets
  worker_secrets       = local.worker_secrets
  seed_secrets         = local.seed_secrets
  frontend_environment = var.frontend_extra_environment

  api_port                  = local.api_port
  frontend_port             = local.frontend_port
  api_target_group_arn      = module.alb.api_target_group_arn
  frontend_target_group_arn = module.alb.frontend_target_group_arn

  sizes              = var.task_sizes
  counts             = var.task_counts
  queue_name         = module.queue.queue_name
  log_retention_days = var.log_retention_days
  container_insights = var.container_insights

  # Target groups must be attached to a listener before a service can register with them,
  # and the roles need their policies before tasks start.
  depends_on = [module.alb, module.iam]
}
