output "public_url" {
  description = "The platform."
  value       = module.platform.public_url
}

output "cluster_name" {
  description = "EKS cluster: aws eks update-kubeconfig --name <this> --region <region>."
  value       = module.eks.cluster_name
}

output "argocd" {
  description = "How to reach Argo CD."
  value       = "kubectl -n argocd port-forward svc/argocd-server 8081:80, then http://localhost:8081 as admin with: kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d"
}

output "buckets" {
  description = "S3 buckets."
  value       = module.data.buckets
}
