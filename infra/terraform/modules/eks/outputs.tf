output "cluster_name" {
  description = "Cluster name."
  value       = module.eks.cluster_name
}

output "cluster_endpoint" {
  description = "Kubernetes API endpoint."
  value       = module.eks.cluster_endpoint
}

output "cluster_certificate_authority_data" {
  description = "Base64 cluster CA."
  value       = module.eks.cluster_certificate_authority_data
}

output "cluster_arn" {
  description = "Cluster ARN."
  value       = module.eks.cluster_arn
}

output "node_security_group_id" {
  description = "Security group of the workers (and of every pod: VPC CNI without per-pod groups)."
  value       = module.eks.node_security_group_id
}

output "cluster_primary_security_group_id" {
  description = "The cluster's primary security group."
  value       = module.eks.cluster_primary_security_group_id
}
