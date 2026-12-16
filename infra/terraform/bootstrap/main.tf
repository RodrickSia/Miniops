# Account-level prerequisites for the environments in envs/:
#  - an S3 bucket for Terraform state (native S3 locking, no DynamoDB table)
#  - GitHub Actions OIDC and three CI roles: release (push images), plan (read-only) and apply
#  - a read-only deploy key for Argo CD, kept in SSM Parameter Store so CI never needs GitHub admin rights

data "aws_caller_identity" "current" {}

locals {
  account_id = data.aws_caller_identity.current.account_id
  repo       = "${var.github_owner}/${var.github_repository}"
}

# --- Terraform state ------------------------------------------------------------------------------

resource "aws_s3_bucket" "state" {
  bucket = "${var.name}-tfstate-${local.account_id}"

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "state" {
  bucket = aws_s3_bucket.state.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "state" {
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "state" {
  bucket = aws_s3_bucket.state.id

  rule {
    id     = "old-versions"
    status = "Enabled"
    filter {}

    noncurrent_version_expiration {
      noncurrent_days = 90
    }
  }
}

data "aws_iam_policy_document" "state_tls" {
  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.state.arn, "${aws_s3_bucket.state.arn}/*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "state" {
  bucket = aws_s3_bucket.state.id
  policy = data.aws_iam_policy_document.state_tls.json
}

# --- GitHub Actions -------------------------------------------------------------------------------

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_policy_document" "github_trust" {
  for_each = {
    release = ["repo:${local.repo}:ref:refs/heads/main"]
    plan    = ["repo:${local.repo}:pull_request", "repo:${local.repo}:ref:refs/heads/main"]
    apply   = [for env in var.github_environments : "repo:${local.repo}:environment:${env}"]
  }

  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = "StringLike"
      variable = "token.actions.githubusercontent.com:sub"
      values   = each.value
    }
  }
}

resource "aws_iam_role" "github" {
  for_each = data.aws_iam_policy_document.github_trust

  name                 = "${var.name}-github-${each.key}"
  description          = "GitHub Actions (${local.repo}): ${each.key}"
  assume_role_policy   = each.value.json
  max_session_duration = 3600
}

# release: build and push images to the platform's ECR repositories
data "aws_iam_policy_document" "release" {
  statement {
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  statement {
    actions = [
      "ecr:BatchCheckLayerAvailability",
      "ecr:BatchGetImage",
      "ecr:CompleteLayerUpload",
      "ecr:DescribeImages",
      "ecr:GetDownloadUrlForLayer",
      "ecr:InitiateLayerUpload",
      "ecr:PutImage",
      "ecr:UploadLayerPart",
    ]
    resources = ["arn:aws:ecr:*:${local.account_id}:repository/${var.name}*"]
  }
}

resource "aws_iam_role_policy" "release" {
  name   = "push-images"
  role   = aws_iam_role.github["release"].id
  policy = data.aws_iam_policy_document.release.json
}

# plan: read everything, and take the state lock
resource "aws_iam_role_policy_attachment" "plan_read_only" {
  role       = aws_iam_role.github["plan"].name
  policy_arn = "arn:aws:iam::aws:policy/ReadOnlyAccess"
}

data "aws_iam_policy_document" "plan" {
  statement {
    sid       = "StateLock"
    actions   = ["s3:PutObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.state.arn}/*.tflock"]
  }

  statement {
    sid       = "DeployKey"
    actions   = ["kms:Decrypt"]
    resources = ["*"]

    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["ssm.${var.region}.amazonaws.com"]
    }
  }
}

resource "aws_iam_role_policy" "plan" {
  name   = "state-lock"
  role   = aws_iam_role.github["plan"].id
  policy = data.aws_iam_policy_document.plan.json
}

# apply: creates IAM roles, VPCs, clusters and databases. Only runs from protected GitHub environments.
resource "aws_iam_role_policy_attachment" "apply_admin" {
  role       = aws_iam_role.github["apply"].name
  policy_arn = "arn:aws:iam::aws:policy/AdministratorAccess"
}

# --- Argo CD deploy key ---------------------------------------------------------------------------

resource "tls_private_key" "argocd" {
  algorithm = "ED25519"
}

resource "github_repository_deploy_key" "argocd" {
  title      = "Argo CD (${var.name}, read-only)"
  repository = var.github_repository
  key        = tls_private_key.argocd.public_key_openssh
  read_only  = true
}

resource "aws_ssm_parameter" "argocd_deploy_key" {
  name        = "/${var.name}/argocd/repo-ssh-key"
  description = "Read-only deploy key Argo CD uses to read ${local.repo}"
  type        = "SecureString"
  value       = tls_private_key.argocd.private_key_openssh
}

# --- Container images -------------------------------------------------------------------------------
# Shared by every environment: CI pushes once, and dev and prod run the same image digests.

locals {
  repositories = toset([
    "api", "ui", "mlflow", "agent", "serving", "terraform-runner", "monitor",
    "py311-sklearn", "py311-torch-cpu",
    "envs", "envs-cache", # custom environments built by Kaniko, and its layer cache
  ])
}

resource "aws_ecr_repository" "images" {
  for_each = local.repositories

  name                 = "${var.name}/${each.key}"
  image_tag_mutability = "MUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "AES256"
  }
}

locals {
  untagged_rule = {
    rulePriority = 1
    description  = "Drop untagged images after a week"
    selection    = { tagStatus = "untagged", countType = "sinceImagePushed", countUnit = "days", countNumber = 7 }
    action       = { type = "expire" }
  }
  # Release tags are commit SHAs: keep the latest ones (rollbacks). Custom environment images stay as long
  # as a project may still use them; Kaniko's layer cache is rebuilt when it expires.
  lifecycle_rules = {
    default = [local.untagged_rule, {
      rulePriority = 2
      description  = "Keep the 15 most recent images"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 15 }
      action       = { type = "expire" }
    }]
    envs = [local.untagged_rule]
    "envs-cache" = [local.untagged_rule, {
      rulePriority = 2
      description  = "Expire cached layers after 30 days"
      selection    = { tagStatus = "any", countType = "sinceImagePushed", countUnit = "days", countNumber = 30 }
      action       = { type = "expire" }
    }]
  }
}

resource "aws_ecr_lifecycle_policy" "images" {
  for_each   = aws_ecr_repository.images
  repository = each.value.name

  policy = jsonencode({
    rules = lookup(local.lifecycle_rules, each.key, local.lifecycle_rules.default)
  })
}
