variable "region" {
  description = "AWS region."
  type        = string
  default     = "us-east-1"
}

variable "name" {
  description = "Environment name prefix (cluster, database, buckets, load balancer)."
  type        = string
  default     = "minibricks-prod"
}

variable "environment" {
  description = "Selects deploy/values/<environment>/values.yaml."
  type        = string
  default     = "prod"
}

variable "image_registry" {
  description = "Registry prefix of the platform images (bootstrap output image_registry)."
  type        = string
}

variable "repo_url" {
  description = "Repository Argo CD deploys from (bootstrap output repository_url)."
  type        = string
}

variable "target_revision" {
  description = "Branch Argo CD follows."
  type        = string
  default     = "main"
}

variable "db_instance_class" {
  description = "RDS instance class."
  type        = string
  default     = "db.t4g.small"
}

variable "deploy_key_parameter" {
  description = "SSM parameter with Argo CD's deploy key (bootstrap output deploy_key_parameter)."
  type        = string
  default     = "/minibricks/argocd/repo-ssh-key"
}

variable "kubernetes_version" {
  description = "EKS Kubernetes version."
  type        = string
  default     = "1.37"
}

variable "node_instance_types" {
  description = "Worker instance types."
  type        = list(string)
  default     = ["t3.large"]
}

variable "node_capacity_type" {
  description = "ON_DEMAND or SPOT. With SPOT, list several instance types of the same size so a reclaimed type can be replaced by another."
  type        = string
  default     = "ON_DEMAND"
}

variable "node_count" {
  description = "Workers (one per AZ at three)."
  type        = number
  default     = 3
}

variable "cluster_admin_arns" {
  description = "IAM principals with cluster admin: everyone who runs terraform apply, so your own IAM user or role and the CI apply role (bootstrap output github_role_arns.apply)."
  type        = list(string)
  default     = []
}

variable "cluster_viewer_arns" {
  description = "IAM principals with read access, e.g. the CI plan role (bootstrap output github_role_arns.plan)."
  type        = list(string)
  default     = []
}

variable "api_access_cidrs" {
  description = "Addresses allowed to reach the Kubernetes API."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "ingress_cidrs" {
  description = "Addresses allowed to reach the platform."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "public_url" {
  description = "Custom URL pointing at the load balancer; empty uses its DNS name."
  type        = string
  default     = ""
}
