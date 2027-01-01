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
