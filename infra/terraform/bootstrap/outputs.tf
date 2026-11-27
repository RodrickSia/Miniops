output "state_bucket" {
  description = "Terraform state bucket: terraform init -backend-config=\"bucket=<this>\" in envs/<env>."
  value       = aws_s3_bucket.state.bucket
}

output "region" {
  description = "Region of the state bucket."
  value       = var.region
}

output "github_role_arns" {
  description = "Set as GitHub repository variables AWS_RELEASE_ROLE_ARN, AWS_PLAN_ROLE_ARN and AWS_APPLY_ROLE_ARN."
  value       = { for key, role in aws_iam_role.github : key => role.arn }
}

output "deploy_key_parameter" {
  description = "SSM parameter holding Argo CD's private deploy key."
  value       = aws_ssm_parameter.argocd_deploy_key.name
}

output "repository_url" {
  description = "Repository URL Argo CD clones over SSH."
  value       = "git@github.com:${local.repo}.git"
}

output "image_registry" {
  description = "Registry prefix for the platform's images (Helm value image.registry)."
  value       = "${data.aws_caller_identity.current.account_id}.dkr.ecr.${var.region}.amazonaws.com/${var.name}"
}
