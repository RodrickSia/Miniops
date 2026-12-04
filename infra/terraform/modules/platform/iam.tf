# Workload IAM through EKS Pod Identity: one least-privilege role per platform service account, and one
# shared role for runs whose S3 access is scoped to the run's own namespace by a session tag.

data "aws_caller_identity" "current" {}

locals {
  account_id    = data.aws_caller_identity.current.account_id
  registry_name = element(split("/", var.image_registry), 1) # e.g. minibricks
  repo_arn      = "arn:aws:ecr:${var.region}:${local.account_id}:repository/${local.registry_name}"
  bucket_arn    = { for key, bucket in var.buckets : key => "arn:aws:s3:::${bucket}" }
  namespace_tag = "$${aws:PrincipalTag/kubernetes-namespace}"
}

data "aws_iam_policy_document" "ecr_pull" {
  statement {
    sid       = "RegistryLogin"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  statement {
    sid       = "PullPlatformImages"
    actions   = ["ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:DescribeImages", "ecr:GetDownloadUrlForLayer"]
    resources = ["${local.repo_arn}/*"]
  }
}

data "aws_iam_policy_document" "ecr_push_envs" {
  statement {
    sid       = "PushEnvironmentImages"
    actions   = ["ecr:CompleteLayerUpload", "ecr:InitiateLayerUpload", "ecr:PutImage", "ecr:UploadLayerPart"]
    resources = ["${local.repo_arn}/envs", "${local.repo_arn}/envs-cache"]
  }
}

# --- API ------------------------------------------------------------------------------------------

data "aws_iam_policy_document" "api" {
  source_policy_documents = [data.aws_iam_policy_document.ecr_pull.json, data.aws_iam_policy_document.ecr_push_envs.json]

  statement {
    sid       = "ListBuckets"
    actions   = ["s3:ListBucket"]
    resources = [local.bucket_arn.artifacts, local.bucket_arn.data]
  }

  statement {
    sid       = "Objects"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:AbortMultipartUpload"]
    resources = ["${local.bucket_arn.artifacts}/*", "${local.bucket_arn.data}/*"]
  }

  # A Pod Identity association for every project namespace's runner service account.
  statement {
    sid = "RunnerAssociations"
    actions = [
      "eks:CreatePodIdentityAssociation",
      "eks:DeletePodIdentityAssociation",
      "eks:DescribePodIdentityAssociation",
      "eks:ListPodIdentityAssociations",
    ]
    resources = [var.cluster_arn, "arn:aws:eks:${var.region}:${local.account_id}:podidentityassociation/${var.cluster_name}/*"]
  }

  statement {
    sid       = "PassRunnerRole"
    actions   = ["iam:GetRole", "iam:PassRole"]
    resources = [module.runner_identity.iam_role_arn]
  }
}

module "api_identity" {
  source  = "terraform-aws-modules/eks-pod-identity/aws"
  version = "~> 2.12"

  name                    = "${var.name}-api"
  attach_custom_policy    = true
  source_policy_documents = [data.aws_iam_policy_document.api.json]

  associations = {
    api = { cluster_name = var.cluster_name, namespace = local.namespace, service_account = "minibricks-api" }
  }
}

# --- MLflow ---------------------------------------------------------------------------------------

data "aws_iam_policy_document" "mlflow" {
  statement {
    sid       = "ListArtifacts"
    actions   = ["s3:ListBucket"]
    resources = [local.bucket_arn.artifacts]

    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["mlflow", "mlflow/*"]
    }
  }

  statement {
    sid       = "Artifacts"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:AbortMultipartUpload"]
    resources = ["${local.bucket_arn.artifacts}/mlflow/*"]
  }
}

module "mlflow_identity" {
  source  = "terraform-aws-modules/eks-pod-identity/aws"
  version = "~> 2.12"

  name                    = "${var.name}-mlflow"
  attach_custom_policy    = true
  source_policy_documents = [data.aws_iam_policy_document.mlflow.json]

  associations = {
    mlflow = { cluster_name = var.cluster_name, namespace = local.namespace, service_account = "mlflow" }
  }
}

# --- Kaniko (custom environment builds) -----------------------------------------------------------

data "aws_iam_policy_document" "kaniko" {
  source_policy_documents = [data.aws_iam_policy_document.ecr_pull.json, data.aws_iam_policy_document.ecr_push_envs.json]

  statement {
    sid       = "BuildContexts"
    actions   = ["s3:GetObject"]
    resources = ["${local.bucket_arn.artifacts}/*/build-contexts/*"]
  }
}

module "kaniko_identity" {
  source  = "terraform-aws-modules/eks-pod-identity/aws"
  version = "~> 2.12"

  name                    = "${var.name}-kaniko"
  attach_custom_policy    = true
  source_policy_documents = [data.aws_iam_policy_document.kaniko.json]

  associations = {
    kaniko = { cluster_name = var.cluster_name, namespace = local.namespace, service_account = "kaniko" }
  }
}

# --- Terraform runner (BYO EC2 machines) ----------------------------------------------------------

data "aws_iam_policy_document" "terraform_runner" {
  statement {
    sid       = "ListState"
    actions   = ["s3:ListBucket"]
    resources = [local.bucket_arn.machines]
  }

  statement {
    sid       = "State"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${local.bucket_arn.machines}/machines/*"]
  }

  # Each project's role trusts this account and requires the project's external ID.
  statement {
    sid       = "ProjectRoles"
    actions   = ["sts:AssumeRole"]
    resources = ["arn:aws:iam::*:role/${var.project_role_name_prefix}*"]
  }
}

module "terraform_runner_identity" {
  source  = "terraform-aws-modules/eks-pod-identity/aws"
  version = "~> 2.12"

  name                    = "${var.name}-terraform-runner"
  attach_custom_policy    = true
  source_policy_documents = [data.aws_iam_policy_document.terraform_runner.json]

  associations = {
    runner = { cluster_name = var.cluster_name, namespace = local.namespace, service_account = "terraform-runner" }
  }
}

# --- Runs (shared by every project namespace; the API creates the associations) ------------------

data "aws_iam_policy_document" "runner" {
  statement {
    sid       = "ListOwnProject"
    actions   = ["s3:ListBucket"]
    resources = [local.bucket_arn.data]

    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = [local.namespace_tag, "${local.namespace_tag}/*"]
    }
  }

  statement {
    sid       = "OwnProjectData"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:AbortMultipartUpload"]
    resources = ["${local.bucket_arn.data}/${local.namespace_tag}/*"]
  }
}

module "runner_identity" {
  source  = "terraform-aws-modules/eks-pod-identity/aws"
  version = "~> 2.12"

  name                    = "${var.name}-runner"
  attach_custom_policy    = true
  source_policy_documents = [data.aws_iam_policy_document.runner.json]
}

# --- AWS Load Balancer Controller -----------------------------------------------------------------

module "lb_controller_identity" {
  source  = "terraform-aws-modules/eks-pod-identity/aws"
  version = "~> 2.12"

  name                            = "${var.name}-lb-controller"
  attach_aws_lb_controller_policy = true

  associations = {
    controller = { cluster_name = var.cluster_name, namespace = "kube-system", service_account = "aws-load-balancer-controller" }
  }
}
