# Set by the platform (TF_VAR_* in the runner); see api/app/services/runctx.py.

variable "machine_id" {
  description = "Platform machine ID."
  type        = string
}

variable "name" {
  description = "Machine name, unique in the project."
  type        = string
}

variable "project" {
  description = "Project slug."
  type        = string
}

variable "region" {
  description = "AWS region to launch in."
  type        = string
}

variable "instance_type" {
  description = "EC2 instance type (x86_64)."
  type        = string
}

variable "role_arn" {
  description = "Role in the project's AWS account that the platform assumes."
  type        = string
}

variable "external_id" {
  description = "The project's external ID, required by the role's trust policy."
  type        = string
  sensitive   = true
}

variable "api_url" {
  description = "Platform URL the agent connects to."
  type        = string
}

variable "agent_image" {
  description = "Agent container image."
  type        = string
}

variable "registration_token" {
  description = "One-time token the agent registers with."
  type        = string
  sensitive   = true
}

variable "registry" {
  description = "Registry to log in to before pulling the agent (the platform's ECR); empty for public images."
  type        = string
  default     = ""
}

variable "registry_username" {
  description = "Registry user name."
  type        = string
  default     = "AWS"
}

variable "registry_password" {
  description = "Short-lived registry password."
  type        = string
  default     = ""
  sensitive   = true
}

variable "labels" {
  description = "Comma-separated machine labels (recorded as a tag; the platform keeps the real list)."
  type        = string
  default     = "runner"
}

variable "subnet_id" {
  description = "Subnet to launch in. Empty: a default subnet of the region's default VPC."
  type        = string
  default     = ""
}

variable "root_volume_gb" {
  description = "Root volume size. Environment images are 1.5-2.5 GB each."
  type        = number
  default     = 60
}

variable "serving_cidrs" {
  description = "Addresses allowed to reach endpoints served on the machine (the platform's NAT addresses)."
  type        = list(string)
  default     = []
}
