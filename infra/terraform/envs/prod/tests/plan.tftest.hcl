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
