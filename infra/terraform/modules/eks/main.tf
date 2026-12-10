# EKS control plane with one managed node group spread over three AZs. Workload IAM uses EKS Pod Identity
# (no IRSA, no node permissions for pods); Kubernetes Secrets are encrypted with a KMS key; VPC CNI
# enforces NetworkPolicy, which isolates project namespaces.

data "aws_caller_identity" "current" {}

# Whoever runs Terraform also deploys into the cluster (the Kubernetes and Helm providers), so they need an
# access entry of their own. Fail at plan time, naming the ARN to add, rather than halfway through apply.
# Nothing references this data source: it is read for its postcondition.
# tflint-ignore: terraform_unused_declarations
data "aws_iam_session_context" "current" {
  arn = data.aws_caller_identity.current.arn

  lifecycle {
    postcondition {
      condition     = contains(concat(var.admin_principal_arns, var.viewer_principal_arns), self.issuer_arn)
      error_message = "${self.issuer_arn} runs Terraform but has no cluster access: add it to cluster_admin_arns."
    }
  }
}

module "eks" {
  source  = "terraform-aws-modules/eks/aws"
  version = "~> 21.30"

  name               = var.name
  kubernetes_version = var.kubernetes_version

  vpc_id     = var.vpc_id
  subnet_ids = var.subnet_ids

  endpoint_public_access       = true
  endpoint_public_access_cidrs = var.public_access_cidrs

  enable_irsa = false
  # Access comes only from the lists below. The module's "cluster creator" entry follows whoever runs
  # Terraform, so an apply from CI after one from a laptop would take the operator's access away (and
  # collide with the CI role's own entry). The KMS key administrators would move the same way.
  enable_cluster_creator_admin_permissions = false
  kms_key_administrators                   = var.admin_principal_arns
  enabled_log_types                        = var.control_plane_log_types
  cloudwatch_log_group_retention_in_days   = 7

  addons = {
    vpc-cni = {
      before_compute       = true
      configuration_values = jsonencode({ enableNetworkPolicy = "true" })
    }
    eks-pod-identity-agent = {
      before_compute = true
    }
    kube-proxy = {}
    coredns    = {}
    aws-ebs-csi-driver = {
      pod_identity_association = [{
        role_arn        = module.ebs_csi_pod_identity.iam_role_arn
        service_account = "ebs-csi-controller-sa"
      }]
    }
    metrics-server = {}
  }

  eks_managed_node_groups = {
    general = {
      ami_type       = "AL2023_x86_64_STANDARD"
      instance_types = var.node_instance_types
      capacity_type  = var.node_capacity_type
      min_size       = var.node_min_size
      max_size       = var.node_max_size
      desired_size   = var.node_desired_size

      block_device_mappings = {
        xvda = {
          device_name = "/dev/xvda"
          ebs = {
            volume_size           = var.node_disk_gb
            volume_type           = "gp3"
            encrypted             = true
            delete_on_termination = true
          }
        }
      }

      update_config = {
        max_unavailable = 1
      }

      labels = {
        "minibricks.io/pool" = "general"
      }
    }
  }

  access_entries = merge(
    { for i, arn in var.admin_principal_arns : "admin-${i}" => {
      principal_arn = arn
      policy_associations = {
        admin = {
          policy_arn   = "arn:aws:eks::aws:cluster-access-policy/AmazonEKSClusterAdminPolicy"
          access_scope = { type = "cluster" }
        }
      }
    } },
    { for i, arn in var.viewer_principal_arns : "viewer-${i}" => {
      principal_arn = arn
      policy_associations = {
        view = {
          policy_arn   = "arn:aws:eks::aws:cluster-access-policy/AmazonEKSAdminViewPolicy"
          access_scope = { type = "cluster" }
        }
      }
    } },
  )
}

module "ebs_csi_pod_identity" {
  source  = "terraform-aws-modules/eks-pod-identity/aws"
  version = "~> 2.12"

  name                      = "${var.name}-ebs-csi"
  attach_aws_ebs_csi_policy = true
}
