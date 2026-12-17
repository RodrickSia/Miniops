# MiniBricks

A Databricks-style MLOps platform for traditional ML and light CPU deep learning: notebooks, training
jobs on serverless Kubernetes or your own machines, experiment tracking, a model registry with a promotion
gate, serving endpoints with rollback, and versioned datasets with lineage. It runs on Amazon EKS across
three availability zones, built with Terraform and deployed by Argo CD from this repository.

The specification and the decision log (why each choice was made) are in [docs/SPEC.md](docs/SPEC.md).

**Status:** the MVP is complete, monitoring included (FR-9, FR-10): Prometheus, Grafana, Loki,
Alertmanager and Tempo (OpenTelemetry traces of the API) run on dev, with platform and project dashboards
and alert rules. See [docs/STATUS.md](docs/STATUS.md) for each requirement and how it was checked.

## What's in the box

| Path | What it is |
|---|---|
| `api/` | FastAPI control plane: auth, projects, run queue and scheduler (leader-elected), Kubernetes and agent backends, MLflow and S3 integration |
| `ui/` | React workspace: notebooks, jobs, experiments, models, serving, data, compute, environments |
| `agent/` | Runner agent for BYO machines; connects out to the platform, runs work in Docker |
| `cli/` | `mb`, the command line (`mb job submit . --wait`) |
| `images/` | Base environments (scikit-learn, XGBoost, LightGBM, PyTorch CPU), serving, MLflow, Terraform runner |
| `deploy/helm/minibricks/` | Helm chart for the platform services |
| `deploy/argocd/` | Argo CD app of apps: Traefik, Argo Rollouts, monitoring and the platform (the API is released as a canary) |
| `deploy/values/` | Per-environment chart values (CI bumps the dev image tag) |
| `deploy/kind/` | The chart on a local kind cluster |
| `monitoring/` | Monitoring chart: Prometheus, Alertmanager, Grafana, Loki, Alloy, MiniBricks alerts and dashboards |
| `infra/terraform/` | `bootstrap` (state, CI roles, registry), modules `network`, `eks`, `data`, `platform`, `compute-node`, environments `dev` and `prod` |
| `tests/e2e/` | End-to-end tests against a running MiniBricks |
| `templates/ml-project/` | Starter repository for platform users, with ML CI |
| `.github/workflows/` | CI, release (images and the GitOps bump) and Terraform plan/apply |

## Run it on your laptop

Needs Docker, [uv](https://docs.astral.sh/uv/), Node 24+ and make.

```sh
make images      # platform images and the scikit-learn environment (tag :dev)
make up          # Postgres, S3 (SeaweedFS), MLflow, the API and the UI on http://localhost:8080
make demo        # demo user and project, a dataset, and this computer registered as a machine
make e2e         # train -> register -> promote -> deploy -> predict -> roll back, against the stack
```

Sign in at http://localhost:8080 as `demo` / `minibricks-demo`. `make ui-dev` serves the UI with hot reload
on http://localhost:5173; `make test` runs every test suite and linter; `make down` stops everything.

Locally there is no Kubernetes, so jobs, notebooks and endpoints run on the registered machine (the agent
in Docker). Serverless compute needs a cluster:

```sh
make kind-up     # kind cluster, Traefik, in-cluster Postgres and S3, then the Helm chart: http://localhost:8090
make kind-e2e    # the same lifecycle check, on serverless compute (Kubernetes Jobs and Deployments)
make kind-down
```

## Deploy to AWS

The dev environment is an EKS cluster with 3 × t3.large over three AZs, RDS PostgreSQL, S3, an NLB, and
Argo CD. **It costs about USD 7.50-8.50 a day while it runs** with Spot workers, as the example settings
have it (about USD 11.60 on demand); destroy it when you are not using it.

Use an IAM admin user or role rather than the account's root user. You need Terraform ≥ 1.10, the AWS CLI,
kubectl, and `gh` signed in to GitHub.

**1. Account bootstrap (once).** State bucket, GitHub OIDC with CI roles, the ECR repositories, and Argo CD's
read-only deploy key (stored in SSM):

```sh
cd infra/terraform/bootstrap
export GITHUB_TOKEN=$(gh auth token)
terraform init && terraform apply
terraform output
```

**2. Images.** Either let CI build them (set the repository variables below, then
`gh workflow run release.yml`), or build and push from your machine:

```sh
make push REGISTRY=$(terraform -chdir=infra/terraform/bootstrap output -raw image_registry) TAG=v1
# then set image.tag: "v1" in deploy/values/dev/values.yaml and push the commit
```

**3. The environment.**

```sh
cd infra/terraform/envs/dev
cp terraform.tfvars.example terraform.tfvars       # fill in from the bootstrap outputs, add your own ARN
git add terraform.tfvars && git commit -m "infra: dev settings" && git push   # CI applies with the same file
terraform init -backend-config="bucket=$(terraform -chdir=../../bootstrap output -raw state_bucket)"
terraform apply                                     # about 20 minutes
aws eks update-kubeconfig --name minibricks-dev --region us-east-1
kubectl -n argocd get applications                  # traefik and minibricks become Synced / Healthy
terraform output public_url
```

`cluster_admin_arns` must list everyone who runs `terraform apply` (you and the CI apply role): the plan
stops with the ARN to add if the identity running it has no cluster access. Terraform creates the cluster,
the database and buckets, the workload IAM roles, the load balancer, Argo CD and its root Application.
Argo CD then deploys Traefik and MiniBricks from `main`. The first user to sign up becomes an admin.

**4. CI/CD (optional).** Add the bootstrap outputs as repository variables:

```sh
gh variable set AWS_RELEASE_ROLE_ARN --body <github_role_arns.release>
gh variable set AWS_PLAN_ROLE_ARN    --body <github_role_arns.plan>
gh variable set AWS_APPLY_ROLE_ARN   --body <github_role_arns.apply>
gh variable set IMAGE_REGISTRY       --body <image_registry>
gh variable set TF_STATE_BUCKET      --body <state_bucket>
```

Then merges to `main` build and push images and bump `deploy/values/dev`, which Argo CD rolls out;
pull requests touching `infra/terraform` get a plan as a comment; merges apply dev through the `dev`
GitHub environment. Add required reviewers to the `dev` and `prod` environments.

**Tear down.** Delete project namespaces first, so their volumes are released, then destroy:

```sh
kubectl delete namespace -l minibricks.io/managed=true --wait
cd infra/terraform/envs/dev && terraform destroy
```

The bootstrap stack (state bucket, ECR, CI roles) costs cents a month and can stay.

## Tests

| Suite | Where | Runs |
|---|---|---|
| API unit tests (query templates, alert rendering) | `api/tests/unit` | `make test-api` (both API suites) |
| API integration tests (real Postgres, fake Kubernetes, MLflow, Prometheus) | `api/tests/integration` | `make test-api` |
| Image scripts (serving wrapper, `mb-run`, the drift job) | `images/tests` | `make test-images` |
| Agent and CLI | `agent/tests`, `cli/tests` | `make test-agent`, `make test-cli` |
| End to end, against a running MiniBricks | `tests/e2e` | `make test-e2e URL=http://localhost:8090` |

The end-to-end suite signs up two throwaway users and goes through one project's life: tokens, project
isolation, datasets, a training job with parameters, secrets and a dataset, failed, cancelled and re-run
jobs, the promotion gate, an endpoint with prediction, update and rollback, inference logging, a drift
check on shifted data, endpoint metrics in Prometheus, alert rules, log search scoped to the project,
and a notebook server. It deletes the project at the end. It takes 5 to 10 minutes; the `e2e` workflow
runs it on demand against any URL.

## Monitoring

Each project has a **Monitoring** page:
- jobs per hour, failure rate, run times and queue wait
- per-endpoint requests, latency (p50/p95/p99) and errors by model version, and predicted classes
- drift checks with per-feature scores and the Evidently report
- log search
- alert rules that notify Slack, Discord, a webhook or email

Metrics and logs are read through the API with the project's namespace fixed in every query, so one
project cannot see another's.

Endpoints log a sample of their requests (Parquet, PII columns hashed) and a drift job compares the
last day of requests with the model's training dataset every hour. Org admins also get Grafana at
`/grafana`, with platform and project dashboards. Operator alerts cover the API, the scheduler, the
queue, nodes, disks and machines.

## Known limitations

- **HTTP only.** The load balancer listens on port 80. For HTTPS, point a domain at it, add an ACM
  certificate and a TLS listener, and set `public_url` and `api.cookieSecure`.
- **MLflow's own UI is shared.** `/mlflow` requires a signed-in user, and MiniBricks scopes experiments
  and models per project in its own pages and APIs, but MLflow's native UI lists every project's
  experiments to any signed-in user.
- **Machine agents are trusted.** A BYO machine receives registry credentials that can pull platform
  images and push environment images. Register only machines you control.
- **Log search** covers platform pods only. A BYO machine's run logs are on the run's page, not in Loki.
- MLflow links printed in run logs use the in-cluster address; open runs from the MiniBricks UI instead.
