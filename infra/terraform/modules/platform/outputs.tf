output "public_url" {
  description = "Where users reach the platform."
  value       = local.public_url
}

output "load_balancer_dns_name" {
  description = "DNS name of the platform's load balancer (point a custom domain here)."
  value       = aws_lb.this.dns_name
}

output "target_group_arn" {
  description = "Target group Traefik's pods register in."
  value       = aws_lb_target_group.web.arn
}

output "runner_role_arn" {
  description = "Role shared by project runs (S3 scoped to the run's namespace)."
  value       = module.runner_identity.iam_role_arn
}

output "workload_role_arns" {
  description = "Pod Identity roles of the platform's service accounts."
  value = {
    api              = module.api_identity.iam_role_arn
    mlflow           = module.mlflow_identity.iam_role_arn
    kaniko           = module.kaniko_identity.iam_role_arn
    terraform-runner = module.terraform_runner_identity.iam_role_arn
    lb-controller    = module.lb_controller_identity.iam_role_arn
    runner           = module.runner_identity.iam_role_arn
  }
}
