variable "region" {
  description = "Region for the state bucket and the platform."
  type        = string
  default     = "us-east-1"
}

variable "name" {
  description = "Prefix for everything created here."
  type        = string
  default     = "minibricks"
}

variable "github_owner" {
  description = "GitHub user or organization that owns the repository."
  type        = string
  default     = "RodrickSia"
}

variable "github_repository" {
  description = "Repository name (CI roles trust its workflows; Argo CD reads it with a deploy key)."
  type        = string
  default     = "Miniops"
}

variable "github_environments" {
  description = "GitHub environments whose workflows may apply Terraform (protect them with required reviewers)."
  type        = list(string)
  default     = ["dev", "prod"]
}
