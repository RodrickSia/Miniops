variable "name" {
  description = "Name prefix."
  type        = string
}

variable "vpc_id" {
  description = "VPC ID."
  type        = string
}

variable "subnet_ids" {
  description = "Private subnets for the database."
  type        = list(string)
}

variable "client_security_groups" {
  description = "Security groups allowed to reach PostgreSQL (the EKS workers: pods use their group), by a name fixed in configuration."
  type        = map(string)
}

variable "db_instance_class" {
  description = "RDS instance class."
  type        = string
  default     = "db.t4g.micro"
}

variable "db_engine_version" {
  description = "PostgreSQL major version (RDS keeps the minor version current)."
  type        = string
  default     = "18"
}

variable "db_allocated_storage_gb" {
  description = "Initial storage; grows automatically up to four times this."
  type        = number
  default     = 20
}

variable "db_multi_az" {
  description = "Standby in a second AZ."
  type        = bool
  default     = false
}

variable "db_backup_retention_days" {
  description = "Automated backup retention (0 turns backups off)."
  type        = number
  default     = 1
}

variable "deletion_protection" {
  description = "Protect the database from deletion, and keep a final snapshot when it is deleted."
  type        = bool
  default     = false
}

variable "force_destroy" {
  description = "Allow destroying buckets that still contain objects (dev environments)."
  type        = bool
  default     = false
}
