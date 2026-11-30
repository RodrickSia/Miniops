output "db_host" {
  description = "PostgreSQL host."
  value       = aws_db_instance.this.address
}

output "db_port" {
  description = "PostgreSQL port."
  value       = aws_db_instance.this.port
}

output "db_username" {
  description = "PostgreSQL user."
  value       = aws_db_instance.this.username
}

output "db_password" {
  description = "PostgreSQL password."
  value       = random_password.db.result
  sensitive   = true
}

output "buckets" {
  description = "Bucket names by purpose (artifacts, data, machines)."
  value       = { for key, bucket in aws_s3_bucket.this : key => bucket.bucket }
}

output "bucket_arns" {
  description = "Bucket ARNs by purpose."
  value       = { for key, bucket in aws_s3_bucket.this : key => bucket.arn }
}
