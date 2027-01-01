terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # Remote state. The values are supplied at init time so that nothing account-specific is committed:
  #
  #   cp backend.hcl.example backend.hcl     # then edit the bucket name
  #   terraform init -backend-config=backend.hcl
  #
  # The state bucket is created once by hand (docs/deploy.md, step 1).
  backend "s3" {}
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = merge(
      {
        Project     = var.project
        Environment = var.environment
        ManagedBy   = "terraform"
      },
      var.extra_tags,
    )
  }
}
