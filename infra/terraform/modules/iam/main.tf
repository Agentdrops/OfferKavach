data "aws_caller_identity" "current" {}

locals {
  bedrock_resource_arns = length(var.bedrock_resource_arns) > 0 ? var.bedrock_resource_arns : [
    "arn:aws:bedrock:*::foundation-model/anthropic.*",
    "arn:aws:bedrock:*:${data.aws_caller_identity.current.account_id}:inference-profile/*anthropic.*",
  ]
}

data "aws_iam_policy_document" "ecs_tasks_assume" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

# ---------- execution roles: what ECS itself needs to start a task (pull image, write logs, read secrets) ----------

locals {
  execution_secret_arns = {
    api      = var.api_secret_arns
    worker   = var.worker_secret_arns
    frontend = []
    # Separate from "api" so that the long-running API and the migration task cannot be handed
    # the first officer's password.
    seed = var.seed_secret_arns
  }
}

resource "aws_iam_role" "execution" {
  for_each = local.execution_secret_arns

  name               = "${var.name}-${each.key}-execution"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_assume.json
}

resource "aws_iam_role_policy_attachment" "execution" {
  for_each = aws_iam_role.execution

  role       = each.value.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

data "aws_iam_policy_document" "execution_secrets" {
  for_each = { for k, arns in local.execution_secret_arns : k => arns if length(arns) > 0 }

  statement {
    sid       = "ReadInjectedSecrets"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = each.value
  }
}

resource "aws_iam_role_policy" "execution_secrets" {
  for_each = data.aws_iam_policy_document.execution_secrets

  name   = "read-secrets"
  role   = aws_iam_role.execution[each.key].id
  policy = each.value.json
}

# ---------- task roles: what the application code may do ----------

resource "aws_iam_role" "api" {
  name               = "${var.name}-api-task"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_assume.json
}

resource "aws_iam_role" "worker" {
  name               = "${var.name}-worker-task"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_assume.json
}

# The frontend calls no AWS API, so its role has no policy.
resource "aws_iam_role" "frontend" {
  name               = "${var.name}-frontend-task"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_assume.json
}

# The run-once seed task only talks to the database, so its role has no policy either. It has its
# own role because its command can be replaced in `aws ecs run-task`: with the API's role that
# command could send jobs to the queue and read or write the bucket.
resource "aws_iam_role" "seed" {
  name               = "${var.name}-seed-task"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_assume.json
}

data "aws_iam_policy_document" "api" {
  statement {
    sid       = "EnqueueJobs"
    actions   = ["sqs:SendMessage", "sqs:GetQueueAttributes", "sqs:GetQueueUrl"]
    resources = [var.queue_arn]
  }

  statement {
    sid       = "ReadObjects"
    actions   = ["s3:GetObject"]
    resources = ["${var.bucket_arn}/*"]
  }

  statement {
    sid       = "ListBucket"
    actions   = ["s3:ListBucket"]
    resources = [var.bucket_arn]
  }

  dynamic "statement" {
    for_each = var.api_s3_write ? [1] : []

    content {
      sid       = "StoreUploads"
      actions   = ["s3:PutObject"]
      resources = ["${var.bucket_arn}/*"]
    }
  }
}

resource "aws_iam_role_policy" "api" {
  name   = "app"
  role   = aws_iam_role.api.id
  policy = data.aws_iam_policy_document.api.json
}

data "aws_iam_policy_document" "worker" {
  statement {
    sid = "ConsumeJobs"
    actions = concat(
      [
        "sqs:ReceiveMessage",
        "sqs:DeleteMessage",
        "sqs:ChangeMessageVisibility",
        "sqs:GetQueueAttributes",
        "sqs:GetQueueUrl",
      ],
      var.worker_can_enqueue ? ["sqs:SendMessage"] : [],
    )
    resources = [var.queue_arn]
  }

  statement {
    sid       = "ReadWriteObjects"
    actions   = ["s3:GetObject", "s3:PutObject"]
    resources = ["${var.bucket_arn}/*"]
  }

  statement {
    sid       = "ListBucket"
    actions   = ["s3:ListBucket"]
    resources = [var.bucket_arn]
  }

  statement {
    sid       = "SendEmailFromConfiguredIdentity"
    actions   = ["ses:SendEmail", "ses:SendRawEmail"]
    resources = [var.ses_identity_arn, var.ses_configuration_set_arn]

    condition {
      test     = "StringEquals"
      variable = "ses:FromAddress"
      values   = [var.email_from_address]
    }
  }

  dynamic "statement" {
    for_each = var.enable_bedrock ? [1] : []

    content {
      sid       = "InvokeBedrockModels"
      actions   = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
      resources = local.bedrock_resource_arns
    }
  }
}

resource "aws_iam_role_policy" "worker" {
  name   = "app"
  role   = aws_iam_role.worker.id
  policy = data.aws_iam_policy_document.worker.json
}
