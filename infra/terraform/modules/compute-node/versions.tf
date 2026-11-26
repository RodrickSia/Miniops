# Applied by the terraform-runner image (images/terraform-runner) as a root module, one state per machine
# (s3://<machines bucket>/machines/<id>.tfstate). The runner passes the backend settings at init.
terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  backend "s3" {}
}

# The runner pod's own identity (EKS Pod Identity) assumes the project's role in the project's account.
# The external ID is per project, so one project cannot make the platform act in another's account.
provider "aws" {
  region = var.region

  assume_role {
    role_arn     = var.role_arn
    external_id  = var.external_id
    session_name = "minibricks-${substr(var.machine_id, 0, 8)}"
  }

  default_tags {
    tags = {
      "minibricks:project"    = var.project
      "minibricks:machine-id" = var.machine_id
      ManagedBy               = "minibricks"
    }
  }
}
