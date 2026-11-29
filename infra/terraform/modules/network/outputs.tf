output "vpc_id" {
  description = "VPC ID."
  value       = module.vpc.vpc_id
}

output "vpc_cidr" {
  description = "VPC address range."
  value       = module.vpc.vpc_cidr_block
}

output "azs" {
  description = "Availability zones in use."
  value       = local.azs
}

output "private_subnet_ids" {
  description = "Private subnets (nodes, pods, database)."
  value       = module.vpc.private_subnets
}

output "public_subnet_ids" {
  description = "Public subnets (load balancer, NAT)."
  value       = module.vpc.public_subnets
}

output "nat_public_ips" {
  description = "The platform's outbound addresses."
  value       = module.vpc.nat_public_ips
}
