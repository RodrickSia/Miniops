variable "name" {
  description = "Cluster name."
  type        = string
}

variable "kubernetes_version" {
  description = "EKS Kubernetes version."
  type        = string
  default     = "1.37"
}

variable "vpc_id" {
  description = "VPC ID."
  type        = string
}

variable "subnet_ids" {
  description = "Private subnets in three AZs for the nodes and the control plane's network interfaces."
  type        = list(string)
}

variable "public_access_cidrs" {
  description = "Addresses allowed to reach the Kubernetes API endpoint."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "node_instance_types" {
  description = "Worker instance types."
  type        = list(string)
  default     = ["t3.large"]
}

variable "node_capacity_type" {
  description = "ON_DEMAND or SPOT. Spot nodes cost far less but can be reclaimed with two minutes' notice."
  type        = string
  default     = "ON_DEMAND"

  validation {
    condition     = contains(["ON_DEMAND", "SPOT"], var.node_capacity_type)
    error_message = "node_capacity_type must be ON_DEMAND or SPOT."
  }
}

variable "node_min_size" {
  description = "Minimum workers (one per AZ)."
  type        = number
  default     = 3
}

variable "node_max_size" {
  description = "Maximum workers."
  type        = number
  default     = 5
}

variable "node_desired_size" {
  description = "Initial workers."
  type        = number
  default     = 3
}

variable "node_disk_gb" {
  description = "Root volume per worker. Environment images are 1.5-2.5 GB each."
  type        = number
  default     = 80
}

variable "control_plane_log_types" {
  description = "Control plane logs sent to CloudWatch (audit logs are the largest)."
  type        = list(string)
  default     = ["authenticator"]
}

variable "admin_principal_arns" {
  description = "IAM principals given cluster admin and KMS key administration: everyone who runs terraform apply (operators and the CI apply role)."
  type        = list(string)
  default     = []
}

variable "viewer_principal_arns" {
  description = "IAM principals given read access to everything, Secrets included (for example the CI plan role)."
  type        = list(string)
  default     = []
}
