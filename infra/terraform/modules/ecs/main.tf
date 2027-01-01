data "aws_region" "current" {}

locals {
  region = data.aws_region.current.region

  runtime_platform = {
    cpuArchitecture       = var.cpu_architecture
    operatingSystemFamily = "LINUX"
  }

  backend_environment = [for k, v in var.backend_environment : { name = k, value = v }]
  api_secrets         = [for k, v in var.api_secrets : { name = k, valueFrom = v }]
  worker_secrets      = [for k, v in var.worker_secrets : { name = k, valueFrom = v }]
  seed_secrets        = [for k, v in var.seed_secrets : { name = k, valueFrom = v }]

  frontend_environment = [
    for k, v in merge(var.frontend_environment, {
      # "api" resolves through ECS Service Connect inside the cluster namespace.
      API_BASE_URL = "http://api:${var.api_port}"
      PORT         = tostring(var.frontend_port)
      HOSTNAME     = "0.0.0.0"
    }) : { name = k, value = v }
  ]

  log_configuration = {
    for svc in ["api", "worker", "frontend", "migrate", "seed"] : svc => {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.this[svc].name
        awslogs-region        = local.region
        awslogs-stream-prefix = svc
      }
    }
  }
}

resource "aws_service_discovery_http_namespace" "this" {
  name        = var.name
  description = "ECS Service Connect namespace: the frontend reaches the API as http://api:${var.api_port}"
}

resource "aws_ecs_cluster" "this" {
  name = var.name

  setting {
    name  = "containerInsights"
    value = var.container_insights ? "enabled" : "disabled"
  }

  service_connect_defaults {
    namespace = aws_service_discovery_http_namespace.this.arn
  }
}

resource "aws_ecs_cluster_capacity_providers" "this" {
  cluster_name       = aws_ecs_cluster.this.name
  capacity_providers = ["FARGATE", "FARGATE_SPOT"]

  default_capacity_provider_strategy {
    capacity_provider = "FARGATE"
    weight            = 1
  }
}

resource "aws_cloudwatch_log_group" "this" {
  for_each = toset(["api", "worker", "frontend", "migrate", "seed", "service-connect"])

  name              = "/ecs/${var.name}/${each.key}"
  retention_in_days = var.log_retention_days
}

# ---------- task definitions ----------

resource "aws_ecs_task_definition" "api" {
  family                   = "${var.name}-api"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.sizes.api.cpu
  memory                   = var.sizes.api.memory
  execution_role_arn       = var.execution_role_arns.api
  task_role_arn            = var.task_role_arns.api

  runtime_platform {
    cpu_architecture        = local.runtime_platform.cpuArchitecture
    operating_system_family = local.runtime_platform.operatingSystemFamily
  }

  container_definitions = jsonencode([
    {
      name      = "api"
      image     = var.backend_image
      essential = true
      command   = ["uvicorn", "offerkavach.main:app", "--host", "0.0.0.0", "--port", tostring(var.api_port)]
      portMappings = [
        {
          name          = "api"
          containerPort = var.api_port
          protocol      = "tcp"
          appProtocol   = "http"
        }
      ]
      environment = local.backend_environment
      secrets     = local.api_secrets
      healthCheck = {
        command = [
          "CMD",
          "python",
          "-c",
          "import urllib.request; urllib.request.urlopen('http://127.0.0.1:${var.api_port}/healthz', timeout=3)",
        ]
        interval    = 30
        timeout     = 5
        retries     = 3
        startPeriod = 30
      }
      logConfiguration = local.log_configuration["api"]
    }
  ])
}

resource "aws_ecs_task_definition" "worker" {
  family                   = "${var.name}-worker"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.sizes.worker.cpu
  memory                   = var.sizes.worker.memory
  execution_role_arn       = var.execution_role_arns.worker
  task_role_arn            = var.task_role_arns.worker

  runtime_platform {
    cpu_architecture        = local.runtime_platform.cpuArchitecture
    operating_system_family = local.runtime_platform.operatingSystemFamily
  }

  container_definitions = jsonencode([
    {
      name        = "worker"
      image       = var.backend_image
      essential   = true
      command     = ["python", "-m", "offerkavach.worker"]
      environment = local.backend_environment
      secrets     = local.worker_secrets
      # Fargate's maximum. On SIGTERM the worker has this long to finish or hand its job back.
      stopTimeout      = 120
      logConfiguration = local.log_configuration["worker"]
    }
  ])
}

resource "aws_ecs_task_definition" "frontend" {
  family                   = "${var.name}-frontend"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.sizes.frontend.cpu
  memory                   = var.sizes.frontend.memory
  execution_role_arn       = var.execution_role_arns.frontend
  task_role_arn            = var.task_role_arns.frontend

  runtime_platform {
    cpu_architecture        = local.runtime_platform.cpuArchitecture
    operating_system_family = local.runtime_platform.operatingSystemFamily
  }

  container_definitions = jsonencode([
    {
      name      = "frontend"
      image     = var.frontend_image
      essential = true
      portMappings = [
        {
          name          = "frontend"
          containerPort = var.frontend_port
          protocol      = "tcp"
          appProtocol   = "http"
        }
      ]
      environment      = local.frontend_environment
      logConfiguration = local.log_configuration["frontend"]
    }
  ])
}

# Run once per release with `aws ecs run-task` (see docs/deploy.md). Not attached to a service.
resource "aws_ecs_task_definition" "migrate" {
  family                   = "${var.name}-migrate"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.sizes.migrate.cpu
  memory                   = var.sizes.migrate.memory
  execution_role_arn       = var.execution_role_arns.api
  task_role_arn            = var.task_role_arns.api

  runtime_platform {
    cpu_architecture        = local.runtime_platform.cpuArchitecture
    operating_system_family = local.runtime_platform.operatingSystemFamily
  }

  container_definitions = jsonencode([
    {
      name             = "migrate"
      image            = var.backend_image
      essential        = true
      command          = ["alembic", "upgrade", "head"]
      environment      = local.backend_environment
      secrets          = local.api_secrets
      logConfiguration = local.log_configuration["migrate"]
    }
  ])
}

# Run once with `aws ecs run-task` to create the first officer (see docs/deploy.md). The officer's
# details are given in a command override; the password is not: it comes from Secrets Manager as
# SEED_PASSWORD, so it never appears in the RunTask call that CloudTrail records. This is a separate
# definition (and execution role) because ECS refuses to start a task whose secret has no value,
# and migrations must keep working after the seed password has been removed. It also has its own
# task role with no permissions and receives only the database login and SEED_PASSWORD: whoever
# may run this task chooses its command, so it must not hold anything the seeding does not need.
resource "aws_ecs_task_definition" "seed" {
  family                   = "${var.name}-seed"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.sizes.migrate.cpu
  memory                   = var.sizes.migrate.memory
  execution_role_arn       = var.execution_role_arns.seed
  task_role_arn            = var.task_role_arns.seed

  runtime_platform {
    cpu_architecture        = local.runtime_platform.cpuArchitecture
    operating_system_family = local.runtime_platform.operatingSystemFamily
  }

  container_definitions = jsonencode([
    {
      name      = "seed"
      image     = var.backend_image
      essential = true
      # Without an override this prints the usage and exits: --college, --email and --name are required.
      command          = ["python", "-m", "offerkavach.seed"]
      environment      = local.backend_environment
      secrets          = local.seed_secrets
      logConfiguration = local.log_configuration["seed"]
    }
  ])
}

# ---------- services ----------

resource "aws_ecs_service" "api" {
  name            = "api"
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.api.arn
  desired_count   = var.counts.api.min
  launch_type     = "FARGATE"

  deployment_minimum_healthy_percent = 100
  deployment_maximum_percent         = 200
  health_check_grace_period_seconds  = 60
  propagate_tags                     = "SERVICE"

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = var.subnet_ids
    security_groups  = [var.security_group_ids.api]
    assign_public_ip = var.assign_public_ip
  }

  # Public webhook path only (the listener rule decides what reaches this target group).
  load_balancer {
    target_group_arn = var.api_target_group_arn
    container_name   = "api"
    container_port   = var.api_port
  }

  # Private path used by the frontend.
  service_connect_configuration {
    enabled   = true
    namespace = aws_service_discovery_http_namespace.this.arn

    service {
      port_name      = "api"
      discovery_name = "api"

      client_alias {
        dns_name = "api"
        port     = var.api_port
      }

      timeout {
        per_request_timeout_seconds = var.api_request_timeout_seconds
        idle_timeout_seconds        = 300
      }
    }

    log_configuration {
      log_driver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.this["service-connect"].name
        awslogs-region        = local.region
        awslogs-stream-prefix = "api"
      }
    }
  }

  lifecycle {
    ignore_changes = [desired_count]
  }

  depends_on = [aws_ecs_cluster_capacity_providers.this]
}

resource "aws_ecs_service" "worker" {
  name            = "worker"
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.worker.arn
  desired_count   = var.counts.worker.min
  launch_type     = "FARGATE"

  # Start the new worker before stopping the old one, so a job is never left without a consumer.
  deployment_minimum_healthy_percent = 100
  deployment_maximum_percent         = 200
  propagate_tags                     = "SERVICE"

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = var.subnet_ids
    security_groups  = [var.security_group_ids.worker]
    assign_public_ip = var.assign_public_ip
  }

  lifecycle {
    ignore_changes = [desired_count]
  }

  depends_on = [aws_ecs_cluster_capacity_providers.this]
}

resource "aws_ecs_service" "frontend" {
  name            = "frontend"
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.frontend.arn
  desired_count   = var.counts.frontend.min
  launch_type     = "FARGATE"

  deployment_minimum_healthy_percent = 100
  deployment_maximum_percent         = 200
  health_check_grace_period_seconds  = 60
  propagate_tags                     = "SERVICE"

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = var.subnet_ids
    security_groups  = [var.security_group_ids.frontend]
    assign_public_ip = var.assign_public_ip
  }

  load_balancer {
    target_group_arn = var.frontend_target_group_arn
    container_name   = "frontend"
    container_port   = var.frontend_port
  }

  # Client only: gets the proxy that resolves http://api:<port>.
  service_connect_configuration {
    enabled   = true
    namespace = aws_service_discovery_http_namespace.this.arn

    log_configuration {
      log_driver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.this["service-connect"].name
        awslogs-region        = local.region
        awslogs-stream-prefix = "frontend"
      }
    }
  }

  lifecycle {
    ignore_changes = [desired_count]
  }

  # The API must be registered in the namespace before frontend tasks start, or they cannot resolve it.
  depends_on = [aws_ecs_service.api]
}
