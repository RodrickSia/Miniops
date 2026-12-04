variable "name" {
  description = "Name prefix (the environment's cluster name)."
  type        = string
}

variable "environment" {
  description = "Environment name; selects deploy/values/<environment>/values.yaml."
  type        = string
}

variable "region" {
  description = "AWS region."
  type        = string
}

variable "cluster_name" {
  description = "EKS cluster name."
  type        = string
}

variable "cluster_arn" {
  description = "EKS cluster ARN."
  type        = string
}

variable "vpc_id" {
  description = "VPC ID."
  type        = string
}

variable "public_subnet_ids" {
  description = "Public subnets for the load balancer."
  type        = list(string)
}

variable "node_security_group_id" {
  description = "Security group of the workers (pods use it too)."
  type        = string
}

variable "nat_public_ips" {
  description = "The platform's outbound addresses."
  type        = list(string)
}

variable "image_registry" {
  description = "Registry prefix of the platform's images, e.g. <account>.dkr.ecr.<region>.amazonaws.com/minibricks."
  type        = string
}

variable "buckets" {
  description = "Bucket names: artifacts, data, machines."
  type        = map(string)
}

variable "db_host" {
  description = "PostgreSQL host."
  type        = string
}

variable "db_port" {
  description = "PostgreSQL port."
  type        = number
  default     = 5432
}

variable "db_username" {
  description = "PostgreSQL user."
  type        = string
}

variable "db_password" {
  description = "PostgreSQL password."
  type        = string
  sensitive   = true
}

variable "repo_url" {
  description = "Git repository Argo CD deploys from (SSH)."
  type        = string
}

variable "target_revision" {
  description = "Branch, tag or commit Argo CD follows."
  type        = string
  default     = "main"
}

variable "deploy_key_parameter" {
  description = "SSM SecureString parameter with Argo CD's private deploy key (bootstrap creates it)."
  type        = string
}

variable "ingress_cidrs" {
  description = "Addresses allowed to reach the platform's load balancer."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "public_url" {
  description = "URL users reach the platform at (a DNS name you point at the load balancer). Empty: http://<load balancer DNS name>."
  type        = string
  default     = ""
}

variable "project_role_name_prefix" {
  description = "Project AWS roles the Terraform runner may assume (in any account, with the project's external ID)."
  type        = string
  default     = "MiniBricks"
}

variable "chart_versions" {
  description = "Helm chart versions installed by Terraform."
  type = object({
    argo_cd                      = optional(string, "10.20.12")
    argocd_apps                  = optional(string, "2.0.10")
    aws_load_balancer_controller = optional(string, "3.8.0")
  })
  default = {}
}
