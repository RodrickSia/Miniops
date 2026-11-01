# MiniBricks

A Databricks-style MLOps platform for traditional ML and light CPU deep learning:
notebooks, training runners (serverless, BYO EC2, self-hosted), model serving,
data versioning and per-project monitoring, running on a distributed k3s control plane on AWS.

The full specification and decision log are in [docs/SPEC.md](docs/SPEC.md).

## Layout
| Path | Purpose |
|---|---|
| `api/` | FastAPI control plane: auth, projects, run queue, scheduler, k8s + agent backends |
| `agent/` | Runner agent for BYO EC2 / self-hosted machines (outbound-only) |
| `ui/` | Web UI |
| `cli/` | `mb` CLI |
| `images/` | Base environment and serving images |
| `infra/terraform/` | `network`, `k3s-cluster`, `data`, `compute-node` modules; `dev`/`prod` envs; `bootstrap` (state bucket + lock table) |
| `deploy/helm/` | Helm chart for platform services |
| `deploy/argocd/` | ArgoCD app-of-apps (MLflow, kube-prometheus-stack, Loki, …) |
| `deploy/values/` | Per-environment Helm values |
| `monitoring/` | Grafana dashboards and Prometheus alert rules (platform + project-scoped) |
| `templates/ml-project/` | Template repo for users' ML projects with ML CI |
| `.github/workflows/` | Platform CI, release (GitOps bump) and Terraform workflows |
