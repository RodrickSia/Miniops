output "instance_id" {
  description = "EC2 instance ID."
  value       = aws_instance.machine.id
}

output "public_ip" {
  description = "Public address (endpoints served on the machine are reached here)."
  value       = aws_instance.machine.public_ip
}

output "private_ip" {
  description = "Private address."
  value       = aws_instance.machine.private_ip
}
