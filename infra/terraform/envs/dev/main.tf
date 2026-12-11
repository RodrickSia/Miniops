# dev: the whole platform in one apply. EKS (3 x t3.large over three AZs), RDS and S3, then the load
# balancer controller, Argo CD and the root Application; Argo CD deploys Traefik and MiniBricks from git.
# Roughly USD 11-12 a day while it runs: terraform destroy when you are done (see README).

terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 3.0"
    }
    helm = {
      source  = "hashicorp/helm"
      version = "~> 3.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project     = "minibricks"
      Environment = var.environment
      ManagedBy   = "terraform"
    }
  }
}

locals {
  kube_exec = {
    api_version = "client.authentication.k8s.io/v1beta1"
    command     = "aws"
    args        = ["eks", "get-token", "--cluster-name", module.eks.cluster_name, "--region", var.region]
  }
}

provider "kubernetes" {
  host                   = module.eks.cluster_endpoint
  cluster_ca_certificate = base64decode(module.eks.cluster_certificate_authority_data)

  exec {
    api_version = local.kube_exec.api_version
    command     = local.kube_exec.command
    args        = local.kube_exec.args
  }
}

provider "helm" {
  kubernetes = {
    host                   = module.eks.cluster_endpoint
    cluster_ca_certificate = base64decode(module.eks.cluster_certificate_authority_data)
    exec                   = local.kube_exec
  }
}

module "network" {
  source = "../../modules/network"

  name               = var.name
  single_nat_gateway = true
}

module "eks" {
  source = "../../modules/eks"

  name                  = var.name
  kubernetes_version    = var.kubernetes_version
  vpc_id                = module.network.vpc_id
  subnet_ids            = module.network.private_subnet_ids
  public_access_cidrs   = var.api_access_cidrs
  node_instance_types   = var.node_instance_types
  node_capacity_type    = var.node_capacity_type
  node_min_size         = var.node_count
  node_desired_size     = var.node_count
  node_max_size         = var.node_count + 2
  admin_principal_arns  = var.cluster_admin_arns
  viewer_principal_arns = var.cluster_viewer_arns
}

module "data" {
  source = "../../modules/data"

  name                      = var.name
  vpc_id                    = module.network.vpc_id
  subnet_ids                = module.network.private_subnet_ids
  client_security_group_ids = [module.eks.node_security_group_id, module.eks.cluster_primary_security_group_id]
  force_destroy             = true # dev: destroy takes the buckets with it
}

module "platform" {
  source = "../../modules/platform"

  name                   = var.name
  environment            = var.environment
  region                 = var.region
  cluster_name           = module.eks.cluster_name
  cluster_arn            = module.eks.cluster_arn
  vpc_id                 = module.network.vpc_id
  public_subnet_ids      = module.network.public_subnet_ids
  node_security_group_id = module.eks.node_security_group_id
  nat_public_ips         = module.network.nat_public_ips
  image_registry         = var.image_registry
  buckets                = module.data.buckets
  db_host                = module.data.db_host
  db_port                = module.data.db_port
  db_username            = module.data.db_username
  db_password            = module.data.db_password
  repo_url               = var.repo_url
  target_revision        = var.target_revision
  deploy_key_parameter   = var.deploy_key_parameter
  ingress_cidrs          = var.ingress_cidrs
  public_url             = var.public_url
}
