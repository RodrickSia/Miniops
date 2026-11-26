# One BYO EC2 machine in a project's AWS account: Amazon Linux 2023 with Docker and the MiniBricks agent.
# The agent dials out to the platform, so the machine needs no inbound access except, optionally, for
# serving endpoints from the platform's addresses.

data "aws_ssm_parameter" "al2023" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

data "aws_vpc" "default" {
  count   = var.subnet_id == "" ? 1 : 0
  default = true
}

data "aws_subnets" "default" {
  count = var.subnet_id == "" ? 1 : 0

  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default[0].id]
  }

  filter {
    name   = "default-for-az"
    values = ["true"]
  }
}

data "aws_subnet" "selected" {
  id = var.subnet_id != "" ? var.subnet_id : sort(data.aws_subnets.default[0].ids)[0]
}

locals {
  short = substr(replace(var.machine_id, "-", ""), 0, 12)
}

resource "aws_security_group" "machine" {
  name_prefix = "minibricks-${local.short}-"
  description = "MiniBricks machine ${var.name} (${var.project}): outbound only"
  vpc_id      = data.aws_subnet.selected.vpc_id

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_egress_rule" "all" {
  security_group_id = aws_security_group.machine.id
  description       = "Agent, image pulls, package installs"
  ip_protocol       = "-1"
  cidr_ipv4         = "0.0.0.0/0"
}

# Docker publishes endpoint containers on ephemeral host ports.
resource "aws_vpc_security_group_ingress_rule" "serving" {
  for_each = toset(var.serving_cidrs)

  security_group_id = aws_security_group.machine.id
  description       = "Serving endpoints, from the platform"
  ip_protocol       = "tcp"
  from_port         = 32768
  to_port           = 60999
  cidr_ipv4         = each.value
}

resource "aws_instance" "machine" {
  ami                         = data.aws_ssm_parameter.al2023.value
  instance_type               = var.instance_type
  subnet_id                   = data.aws_subnet.selected.id
  vpc_security_group_ids      = [aws_security_group.machine.id]
  associate_public_ip_address = true
  user_data_replace_on_change = true

  user_data = templatefile("${path.module}/user-data.sh.tftpl", {
    api_url            = var.api_url
    agent_image        = var.agent_image
    registration_token = var.registration_token
    registry           = var.registry
    registry_username  = var.registry_username
    registry_password  = var.registry_password
  })

  metadata_options {
    http_tokens                 = "required" # IMDSv2 only
    http_put_response_hop_limit = 1          # containers on the bridge network cannot reach it
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = var.root_volume_gb
    encrypted   = true
  }

  tags = {
    Name                = "minibricks-${var.project}-${var.name}"
    "minibricks:labels" = var.labels
  }

  lifecycle {
    ignore_changes = [ami] # a newer AMI must not replace a running machine
  }
}
