# Argo CD, its read access to the repository, and the root Application (app of apps): from here on the
# cluster's workloads come from git (deploy/argocd/apps).

data "aws_ssm_parameter" "deploy_key" {
  name            = var.deploy_key_parameter
  with_decryption = true
}

resource "helm_release" "argocd" {
  name             = "argocd"
  repository       = "https://argoproj.github.io/argo-helm"
  chart            = "argo-cd"
  version          = var.chart_versions.argo_cd
  namespace        = "argocd"
  create_namespace = true
  timeout          = 600

  values = [yamlencode({
    dex           = { enabled = false } # admin login only; reach the UI with kubectl port-forward
    notifications = { enabled = false }
    configs = {
      params = { "server.insecure" = true }
      cm = {
        # Report child Applications' health, so the root's sync waves wait for Traefik before the platform.
        "resource.customizations.health.argoproj.io_Application" = <<-LUA
          hs = {}
          hs.status = "Progressing"
          hs.message = ""
          if obj.status ~= nil and obj.status.health ~= nil then
            hs.status = obj.status.health.status
            if obj.status.health.message ~= nil then
              hs.message = obj.status.health.message
            end
          end
          return hs
        LUA
      }
    }
  })]
}

resource "kubernetes_secret_v1" "repository" {
  metadata {
    name      = "minibricks-repository"
    namespace = helm_release.argocd.namespace
    labels = {
      "argocd.argoproj.io/secret-type" = "repository"
    }
  }

  data = {
    type          = "git"
    url           = var.repo_url
    sshPrivateKey = data.aws_ssm_parameter.deploy_key.value
  }
}

resource "helm_release" "root" {
  name       = "minibricks-root"
  repository = "https://argoproj.github.io/argo-helm"
  chart      = "argocd-apps"
  version    = var.chart_versions.argocd_apps
  namespace  = helm_release.argocd.namespace

  values = [yamlencode({
    applications = {
      minibricks-root = {
        namespace = "argocd"
        project   = "default"
        source = {
          repoURL        = var.repo_url
          targetRevision = var.target_revision
          path           = "deploy/argocd/apps"
          helm = {
            valuesObject = {
              environment    = var.environment
              repoURL        = var.repo_url
              targetRevision = var.target_revision
              imageRegistry  = var.image_registry
              publicUrl      = local.public_url
              traefik        = { targetGroupArn = aws_lb_target_group.web.arn }
            }
          }
        }
        destination = {
          server    = "https://kubernetes.default.svc"
          namespace = "argocd"
        }
        syncPolicy = {
          automated = { prune = true, selfHeal = true }
          retry     = { limit = 10, backoff = { duration = "15s", factor = 2, maxDuration = "5m" } }
        }
      }
    }
  })]

  # The platform's prerequisites must exist before Argo CD deploys it.
  depends_on = [
    kubernetes_secret_v1.repository,
    kubernetes_secret_v1.platform,
    kubernetes_config_map_v1.platform,
    helm_release.lb_controller,
    module.api_identity,
    module.mlflow_identity,
    module.kaniko_identity,
    module.terraform_runner_identity,
  ]
}
