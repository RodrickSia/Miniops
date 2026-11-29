variable "name" {
  description = "Name prefix (also the EKS cluster name the subnets are tagged for)."
  type        = string
}

variable "cidr" {
  description = "VPC address range. Each of three AZs gets a /20 private and a /24 public subnet."
  type        = string
  default     = "10.40.0.0/16"
}

variable "single_nat_gateway" {
  description = "One NAT gateway for all AZs (cheaper; outbound traffic depends on one AZ)."
  type        = bool
  default     = true
}
