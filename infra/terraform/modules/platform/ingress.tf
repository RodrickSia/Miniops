# The public entry point is a Terraform-owned NLB, so its DNS name (the platform URL) is known in the same
# apply. Traefik's pods register in its target group through a TargetGroupBinding (the AWS Load Balancer
# Controller), declared in deploy/argocd/apps.

locals {
  lb_name = substr(var.name, 0, 28)
}

resource "aws_security_group" "lb" {
  name_prefix = "${var.name}-lb-"
  description = "Public load balancer of ${var.name}"
  vpc_id      = var.vpc_id

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_ingress_rule" "lb_http" {
  for_each = toset(var.ingress_cidrs)

  security_group_id = aws_security_group.lb.id
  description       = "HTTP"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
  cidr_ipv4         = each.value
}

resource "aws_vpc_security_group_egress_rule" "lb_to_traefik" {
  security_group_id            = aws_security_group.lb.id
  description                  = "Traefik pods"
  ip_protocol                  = "tcp"
  from_port                    = 8000
  to_port                      = 8000
  referenced_security_group_id = var.node_security_group_id
}

resource "aws_vpc_security_group_ingress_rule" "traefik_from_lb" {
  security_group_id            = var.node_security_group_id
  description                  = "Load balancer to Traefik pods"
  ip_protocol                  = "tcp"
  from_port                    = 8000
  to_port                      = 8000
  referenced_security_group_id = aws_security_group.lb.id
}

resource "aws_lb" "this" {
  name                             = local.lb_name
  load_balancer_type               = "network"
  internal                         = false
  subnets                          = var.public_subnet_ids
  security_groups                  = [aws_security_group.lb.id]
  enable_cross_zone_load_balancing = true
}

resource "aws_lb_target_group" "web" {
  name                 = "${local.lb_name}-web"
  port                 = 8000 # Traefik's web entrypoint in the pod
  protocol             = "TCP"
  target_type          = "ip"
  vpc_id               = var.vpc_id
  deregistration_delay = 30

  health_check {
    protocol            = "TCP"
    interval            = 10
    healthy_threshold   = 2
    unhealthy_threshold = 2
  }
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.this.arn
  port              = 80
  protocol          = "TCP"

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.web.arn
  }
}
