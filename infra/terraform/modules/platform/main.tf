# What the platform needs in the cluster before Argo CD deploys it: a default storage class, the load
# balancer controller, and the platform namespace with its Secret and ConfigMap.

locals {
  namespace  = "minibricks"
  public_url = var.public_url != "" ? trimsuffix(var.public_url, "/") : "http://${aws_lb.this.dns_name}"
}

resource "kubernetes_storage_class_v1" "gp3" {
  metadata {
    name = "gp3"
    annotations = {
      "storageclass.kubernetes.io/is-default-class" = "true"
    }
  }

  storage_provisioner    = "ebs.csi.aws.com"
  reclaim_policy         = "Delete"
  volume_binding_mode    = "WaitForFirstConsumer"
  allow_volume_expansion = true

  parameters = {
    type      = "gp3"
    encrypted = "true"
  }
}

resource "helm_release" "lb_controller" {
  name       = "aws-load-balancer-controller"
  repository = "https://aws.github.io/eks-charts"
  chart      = "aws-load-balancer-controller"
  version    = var.chart_versions.aws_load_balancer_controller
  namespace  = "kube-system"

  values = [yamlencode({
    clusterName = var.cluster_name
    region      = var.region
    vpcId       = var.vpc_id
    serviceAccount = {
      create = true
      name   = "aws-load-balancer-controller"
    }
    # only TargetGroupBindings here: leave other Services alone
    enableServiceMutatorWebhook = false
  })]

  depends_on = [module.lb_controller_identity]
}

resource "kubernetes_namespace_v1" "platform" {
  metadata {
    name = local.namespace
  }
}

resource "random_password" "jwt" {
  length  = 48
  special = false
}

resource "random_bytes" "fernet" {
  length = 32
}

locals {
  db_endpoint = "${var.db_username}:${urlencode(var.db_password)}@${var.db_host}:${var.db_port}"
}

resource "kubernetes_secret_v1" "platform" {
  metadata {
    name      = "minibricks-secrets"
    namespace = kubernetes_namespace_v1.platform.metadata[0].name
  }

  data = {
    MB_DATABASE_URL          = "postgresql+psycopg://${local.db_endpoint}/minibricks"
    MLFLOW_BACKEND_STORE_URI = "postgresql+psycopg2://${local.db_endpoint}/mlflow" # the MLflow image ships psycopg2
    MB_JWT_SECRET            = random_password.jwt.result
    # Fernet wants URL-safe base64
    MB_FERNET_KEY = replace(replace(random_bytes.fernet.base64, "+", "-"), "/", "_")
  }
}

resource "kubernetes_config_map_v1" "platform" {
  metadata {
    name      = "minibricks-platform"
    namespace = kubernetes_namespace_v1.platform.metadata[0].name
  }

  data = {
    AWS_REGION                   = var.region
    AWS_DEFAULT_REGION           = var.region
    MB_S3_REGION                 = var.region
    MB_S3_ARTIFACTS_BUCKET       = var.buckets.artifacts
    MB_S3_DATA_BUCKET            = var.buckets.data
    MB_S3_NAMESPACE_FOLDERS      = "true"
    MB_MACHINES_STATE_BUCKET     = var.buckets.machines
    MB_EKS_CLUSTER_NAME          = var.cluster_name
    MB_RUNNER_ROLE_ARN           = module.runner_identity.iam_role_arn
    MB_PLATFORM_AWS_ACCOUNT_ID   = local.account_id
    MB_PLATFORM_EGRESS_CIDRS     = jsonencode([for ip in var.nat_public_ips : "${ip}/32"])
    MB_STORAGE_CLASS             = kubernetes_storage_class_v1.gp3.metadata[0].name
    MLFLOW_ARTIFACTS_DESTINATION = "s3://${var.buckets.artifacts}/mlflow"
  }
}
