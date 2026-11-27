# Run once per AWS account, with local state (keep terraform.tfstate, or migrate it into the bucket it
# creates). GitHub access for the deploy key: export GITHUB_TOKEN=$(gh auth token)
terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    github = {
      source  = "integrations/github"
      version = "~> 6.0"
    }
    tls = {
      source  = "hashicorp/tls"
      version = "~> 4.0"
    }
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project   = var.name
      ManagedBy = "terraform"
      Stack     = "bootstrap"
    }
  }
}

provider "github" {
  owner = var.github_owner
}
