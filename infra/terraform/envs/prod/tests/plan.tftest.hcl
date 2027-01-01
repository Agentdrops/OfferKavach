# Plans the whole stack against a mocked AWS provider: no credentials, no cloud calls.
# Run with `terraform test` after `terraform init -backend=false`.

mock_provider "aws" {
  override_data {
    target = module.network.data.aws_availability_zones.available
    values = {
      names = ["ap-south-1a", "ap-south-1b", "ap-south-1c"]
    }
  }

  override_data {
    target = module.network.data.aws_region.current
    values = {
      region = "ap-south-1"
    }
  }

  override_data {
    target = module.ecs.data.aws_region.current
    values = {
      region = "ap-south-1"
    }
  }

  override_data {
    target = module.email.data.aws_region.current
    values = {
      region = "ap-south-1"
    }
  }

  override_data {
    target = data.aws_caller_identity.current
    values = {
      account_id = "111111111111"
    }
  }

  override_data {
    target = module.iam.data.aws_caller_identity.current
    values = {
      account_id = "111111111111"
    }
  }

  mock_data "aws_iam_policy_document" {
    defaults = {
      json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}"
    }
  }
}

variables {
  app_domain_name    = "app.example.com"
  certificate_arn    = "arn:aws:acm:ap-south-1:111111111111:certificate/00000000-0000-0000-0000-000000000000"
  ses_domain         = "example.com"
  email_from         = "alerts@example.com"
  backend_image_tag  = "test"
  frontend_image_tag = "test"
}

run "defaults" {
  command = plan

  assert {
    condition     = length(module.network.nat_public_ips) == 1
    error_message = "The default must be a single NAT gateway."
  }

  assert {
    condition     = module.network.app_assign_public_ip == false
    error_message = "Tasks must not get public IPs when a NAT gateway exists."
  }

  assert {
    condition     = output.webhook_base_url == "https://app.example.com/api/v1/webhooks"
    error_message = "Unexpected webhook base URL."
  }

  assert {
    condition     = local.backend_environment["SQS_VISIBILITY_TIMEOUT_SECONDS"] == "900"
    error_message = "The backend must be told the queue's visibility timeout."
  }

  assert {
    condition     = output.seed_task_definition == "offerkavach-prod-seed"
    error_message = "The seed task must have its own task definition."
  }

  assert {
    condition     = contains(keys(local.seed_secrets), "SEED_PASSWORD")
    error_message = "The seed task must receive SEED_PASSWORD from Secrets Manager."
  }

  assert {
    condition     = toset(keys(local.seed_secrets)) == toset(["DB_USER", "DB_PASSWORD", "SEED_PASSWORD"])
    error_message = "The seed task must receive the database login and SEED_PASSWORD and no other secret."
  }

  assert {
    condition     = !contains(keys(local.api_secrets), "SEED_PASSWORD") && !contains(keys(local.worker_secrets), "SEED_PASSWORD")
    error_message = "Only the seed task may receive SEED_PASSWORD."
  }

  assert {
    condition     = contains(keys(output.secret_names), "seed-password")
    error_message = "The seed password secret must be created."
  }
}

run "visibility_timeout_follows_the_variable" {
  command = plan

  variables {
    queue_visibility_timeout_seconds = 1200
  }

  assert {
    condition     = local.backend_environment["SQS_VISIBILITY_TIMEOUT_SECONDS"] == "1200"
    error_message = "SQS_VISIBILITY_TIMEOUT_SECONDS must follow queue_visibility_timeout_seconds."
  }
}

run "visibility_timeout_below_the_investigation_window_is_rejected" {
  command = plan

  variables {
    queue_visibility_timeout_seconds = 599
  }

  expect_failures = [var.queue_visibility_timeout_seconds]
}

run "visibility_timeout_at_the_floor_is_accepted" {
  command = plan

  variables {
    queue_visibility_timeout_seconds = 600
  }

  assert {
    condition     = local.backend_environment["SQS_VISIBILITY_TIMEOUT_SECONDS"] == "600"
    error_message = "SQS_VISIBILITY_TIMEOUT_SECONDS must follow queue_visibility_timeout_seconds."
  }
}

run "extra_environment_cannot_replace_the_visibility_timeout" {
  command = plan

  variables {
    backend_extra_environment = {
      SQS_VISIBILITY_TIMEOUT_SECONDS = "30"
    }
  }

  expect_failures = [var.backend_extra_environment]
}

run "extra_environment_cannot_replace_other_managed_values" {
  command = plan

  variables {
    backend_extra_environment = {
      SQS_QUEUE_URL = "https://sqs.ap-south-1.amazonaws.com/111111111111/other"
    }
  }

  expect_failures = [var.backend_extra_environment]
}

run "extra_environment_cannot_carry_a_secret_name" {
  command = plan

  variables {
    backend_extra_environment = {
      JWT_SECRET = "plain-text-secret"
    }
  }

  expect_failures = [var.backend_extra_environment]
}

run "every_secret_name_is_reserved" {
  command = plan

  assert {
    condition = length(setsubtract(
      setunion(keys(local.api_secrets), keys(local.worker_secrets), keys(local.seed_secrets), ["ANTHROPIC_API_KEY"]),
      local.secret_environment_names,
    )) == 0
    error_message = "A secret-backed variable name is missing from local.secret_environment_names."
  }
}

run "extra_environment_adds_new_variables" {
  command = plan

  variables {
    backend_extra_environment = {
      RULES_WINDOW_DAYS = "60"
    }
  }

  assert {
    condition     = local.backend_environment["RULES_WINDOW_DAYS"] == "60"
    error_message = "A variable that Terraform does not manage must reach the tasks."
  }

  assert {
    condition     = local.backend_environment["SQS_VISIBILITY_TIMEOUT_SECONDS"] == "900"
    error_message = "Managed values must stay as Terraform set them."
  }
}

run "full_database_version_is_rejected" {
  command = plan

  variables {
    db_engine_major_version = "17.4"
  }

  expect_failures = [var.db_engine_major_version]
}

run "more_zones_than_the_region_has_is_rejected" {
  command = plan

  module {
    source = "../../modules/network"
  }

  variables {
    name     = "test"
    az_count = 4
  }

  override_data {
    target = data.aws_availability_zones.available
    values = {
      names = ["ap-south-1a", "ap-south-1b", "ap-south-1c"]
    }
  }

  expect_failures = [var.az_count]
}

run "as_many_zones_as_the_region_has_is_accepted" {
  command = plan

  module {
    source = "../../modules/network"
  }

  variables {
    name     = "test"
    az_count = 3
  }

  override_data {
    target = data.aws_availability_zones.available
    values = {
      names = ["ap-south-1a", "ap-south-1b", "ap-south-1c"]
    }
  }

  override_data {
    target = data.aws_region.current
    values = {
      region = "ap-south-1"
    }
  }

  assert {
    condition     = length(output.public_subnet_ids) == 3
    error_message = "az_count = 3 must create three public subnets."
  }
}

run "email_from_on_a_subdomain_is_accepted" {
  command = plan

  variables {
    email_from = "Alerts@mail.Example.com"
  }
}

run "email_from_on_another_domain_is_rejected" {
  command = plan

  variables {
    email_from = "alerts@notexample.com"
  }

  expect_failures = [var.email_from]
}

run "max_receive_count_at_the_worker_limit_is_rejected" {
  command = plan

  variables {
    queue_max_receive_count = 4
  }

  expect_failures = [var.queue_max_receive_count]
}

run "min_above_max_is_rejected" {
  command = plan

  variables {
    task_counts = {
      api      = { min = 4, max = 3 }
      worker   = { min = 1, max = 3 }
      frontend = { min = 1, max = 3 }
    }
  }

  expect_failures = [var.task_counts]
}

run "fractional_count_is_rejected" {
  command = plan

  variables {
    task_counts = {
      api      = { min = 1, max = 3 }
      worker   = { min = 0.5, max = 3 }
      frontend = { min = 1, max = 3 }
    }
  }

  expect_failures = [var.task_counts]
}

run "worker_scaled_to_zero_is_accepted" {
  command = plan

  variables {
    task_counts = {
      api      = { min = 1, max = 3 }
      worker   = { min = 0, max = 0 }
      frontend = { min = 1, max = 3 }
    }
  }
}

run "no_nat_bedrock_only" {
  command = plan

  variables {
    nat_mode             = "none"
    enable_bedrock       = true
    inject_model_api_key = false
  }

  assert {
    condition     = length(module.network.nat_public_ips) == 0
    error_message = "nat_mode = none must not create NAT gateways."
  }

  assert {
    condition     = module.network.app_assign_public_ip == true
    error_message = "Without NAT, tasks need public IPs."
  }
}

run "per_az_nat" {
  command = plan

  variables {
    nat_mode = "per_az"
  }

  assert {
    condition     = length(module.network.nat_public_ips) == 2
    error_message = "nat_mode = per_az must create one NAT gateway per AZ."
  }
}
