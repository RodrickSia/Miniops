# MiniBricks: a DevOps guide to the codebase

This guide covers everything except the application code (`api/`, `ui/`, `agent/`, `cli/`):
how the platform is built, deployed, run and torn down.

## 1. Mental model

```
Terraform       ──creates──▶  AWS (VPC, EKS, RDS, S3, ECR, IAM) + installs Argo CD
Argo CD         ──syncs────▶  everything in Kubernetes, from Git (GitOps)
Helm chart      ──describes▶  how MiniBricks runs on Kubernetes
GitHub Actions  ──────────▶   builds images and edits Git; it never talks to the cluster
```

Rule of thumb: **infrastructure changes go through Terraform; app and cluster changes go through
Git + Argo CD.** Nobody runs `kubectl apply` or `helm upgrade` by hand. Why: Decision Log D17 in
[SPEC.md](SPEC.md).

## 2. Repository map (ops view)

| Path | What it is | Changed by |
|---|---|---|
| `infra/terraform/bootstrap/` | State bucket, GitHub OIDC + CI roles, ECR repos, Argo CD deploy key | Applied once by hand; its state is local and secret |
| `infra/terraform/modules/network` | VPC, 3 public and 3 private subnets in 3 AZs, 1 NAT gateway | Terraform |
| `infra/terraform/modules/eks` | EKS cluster, managed node group (Spot in dev), add-ons, KMS, access entries | Terraform |
| `infra/terraform/modules/data` | RDS Postgres, S3 buckets (artifacts, data, machines) | Terraform |
| `infra/terraform/modules/platform` | Pod Identity roles, LB controller, NLB, Argo CD, bootstrap Secrets, root app | Terraform |
| `infra/terraform/modules/compute-node` | A user's BYO EC2 machine | Run by the API inside a Kubernetes Job |
| `infra/terraform/envs/{dev,prod}` | Combine the modules; committed `terraform.tfvars` | Terraform (local or CI) |
| `deploy/argocd/` | Root "app of apps" and child Applications (traefik, minibricks) | Git |
| `deploy/helm/minibricks/` | Platform chart: API, UI, MLflow, ingress routes, image pre-puller | Git |
| `deploy/values/{dev,prod}/` | Per-environment values; `image.tag` selects the build that runs | Git (CI bumps dev) |
| `images/` | ML environments + runtime entrypoints (`mb-run`, `mb-serve`, `mb-notebook`) | Git + image builds |
| `.github/workflows/` | `ci.yml`, `release.yml`, `terraform.yml` | Git |
| `deploy/kind/`, `docker-compose.yml` | Local clusters for testing | Local only |
| `templates/ml-project/` | Sample ML repo for end users (its own CI) | Git |

## 3. Reading order

1. [SPEC.md](SPEC.md): the Decision Log (D1–D22) explains every major choice.
2. [README.md](../README.md): setup, the 4 AWS steps, teardown, cost.
3. `infra/terraform/envs/dev/main.tf`, then each module it calls.
4. `deploy/argocd/root-app.yaml`, then `deploy/argocd/apps/templates/`.
5. `deploy/helm/minibricks/templates/` together with `deploy/values/dev/values.yaml`.
6. `.github/workflows/release.yml`: how a commit becomes a running build.

## 4. Key concepts

**Terraform**
- **State:** state lives in S3 (`minibricks-tfstate-<account>`) with native S3 locking. If an apply
  is interrupted, check for a stale lock (`terraform force-unlock <id>`) and for resources AWS
  created that state doesn't know about. Bring those in with `import` blocks rather than destroying
  them.
- **Access control:** EKS admins come only from `cluster_admin_arns` / `cluster_viewer_arns` in
  tfvars. A postcondition fails the plan if the caller is in neither list, so everyone who applies
  (people and the CI apply role) must be listed.

**Cluster**
- **Spot nodes:** dev uses `node_capacity_type = "SPOT"` with 7 instance types, so AWS has more
  capacity pools to fill the nodes from. The node group replaces reclaimed nodes, but there is no
  node autoscaler (no Cluster Autoscaler or Karpenter): the size is fixed at 3 (max 5).
- **Pod Identity:** pods get AWS access without keys. The runner role is limited by a session tag
  to `s3://<data bucket>/<their namespace>/*`.
- **Project isolation:** each project gets namespace `proj-<slug>` with a ResourceQuota, a
  LimitRange and deny-by-default NetworkPolicies (only platform namespaces may reach in).

**Traffic and delivery**
- **Ingress:** NLB → Traefik → routes in `ingressroute.yaml`. `/mlflow` is protected by
  ForwardAuth: Traefik asks the API's `/api/auth/verify` before letting a request in.
- **GitOps:** `release.yml` pushes images tagged with the commit SHA, then commits that tag into
  `deploy/values/dev/values.yaml`; Argo CD syncs it. Rollback = `git revert`.

## 5. Day-to-day operations

AWS CLI: always use `--profile minibricks` (never the root account).

```bash
# cluster access
aws eks update-kubeconfig --name minibricks-dev --region us-east-1 --profile minibricks
kubectl get nodes -L eks.amazonaws.com/capacityType,topology.kubernetes.io/zone

# GitOps health
kubectl -n argocd get applications            # all should be Synced / Healthy
kubectl -n argocd annotate application minibricks-root argocd.argoproj.io/refresh=hard --overwrite

# platform
kubectl -n minibricks get pods
kubectl -n minibricks logs deploy/minibricks-api --tail=100

# a project's workloads (jobs, notebooks, endpoints)
kubectl -n proj-<slug> get jobs,pods,deploy
kubectl get events -n proj-<slug> --sort-by=.lastTimestamp

# infrastructure changes
cd infra/terraform/envs/dev && terraform plan     # review before any apply
```

### Deploying a new build by hand (while `release.yml` is switched off)

1. `make push REGISTRY=<account>.dkr.ecr.us-east-1.amazonaws.com/minibricks TAG=<sha12>`
2. Set `image.tag` in `deploy/values/dev/values.yaml` to that tag; commit and push.
3. Argo CD rolls it out. The API goes out as a canary (below); the UI and MLflow are rolling updates.

### Canary releases of the API

The API is an Argo Rollouts `Rollout` (`api.canary` in the chart, switched on by `rollouts.enabled` in the
Argo CD apps). When its pod template changes (a new image tag, settings), the release goes:

| Step | New version | Old version |
|---|---|---|
| 1. `setWeight: 34`, pause 4 min | 1 pod | 2 pods |
| 2. `setWeight: 67`, pause 2 min | 2 pods | 1 pod |
| 3. done | all pods | none |

There is no traffic router: Traefik spreads requests over all API pods, so the split follows the pod
count. From step 1 on, the AnalysisTemplate `minibricks-api-canary` checks the new pods every minute:

| Check | Pass |
|---|---|
| `smoke-ready`: `GET /readyz` through the `minibricks-api-canary` Service | `ready` (database reachable) |
| `smoke-api`: `GET /api/openapi.json` through the same Service | served |
| `error-rate` (Prometheus) | at most 5% of answers are 5xx |
| `p95-latency` (Prometheus) | at most 2 s |
| `restarts` (kube-state-metrics) | no container restarts |

A failed check, five errors in a row from a check, or new pods not ready within 10 minutes abort the
release: the new pods go away and the old version keeps serving. The alert `MiniBricksCanaryAborted`
fires. The release then stays aborted until the next change to the pod template, or a retry.

```bash
kubectl -n minibricks get rollout minibricks-api            # phase, step
kubectl -n minibricks get analysisrun                        # one per release
kubectl -n minibricks describe analysisrun <name>            # which check failed, and its values
# retry an aborted release (same as `kubectl argo rollouts retry`)
kubectl -n minibricks patch rollout minibricks-api --subresource status --type merge -p '{"status":{"abort":false}}'
# skip the remaining pauses (same as `kubectl argo rollouts promote --full`)
kubectl -n minibricks patch rollout minibricks-api --subresource status --type merge -p '{"status":{"promoteFull":true}}'
```

To undo a release that already finished, revert the tag commit in `deploy/values/dev/values.yaml`:
that is itself released as a canary.

The UI stays on rolling updates. Two UI builds served side by side for minutes would send browsers asset
names that the other build does not have.

### Turning on full CI/CD

Set the repository variables `AWS_RELEASE_ROLE_ARN`, `AWS_PLAN_ROLE_ARN`, `AWS_APPLY_ROLE_ARN` and
`TF_STATE_BUCKET` (the role ARNs are outputs of `bootstrap/`).

## 6. Troubleshooting cheatsheet

| Symptom | Likely cause | Look at |
|---|---|---|
| `BackoffLimitExceeded` on a run | The job's container kept failing | Run logs in the UI, or `kubectl -n proj-<slug> get events` |
| Argo CD app OutOfSync / Degraded | Bad chart values or schema | `kubectl -n argocd describe application <name>` |
| Pods stuck Pending | Nodes full (no node autoscaler) or quota reached | `kubectl describe pod`, `kubectl describe resourcequota -n proj-<slug>` |
| `Failed to fetch dynamically imported module` | Browser tab on an old UI build after a deploy | Hard reload (the UI now also reloads itself) |
| Kubernetes "forbidden" right after an access change | Access entries take a short time to apply | Wait and retry |
| Terraform "state lock" | An interrupted apply | `terraform force-unlock <id>` |

## 7. Cost and teardown

- **Daily cost:** about $7.50–8.50 a day with Spot (EKS control plane $2.40, NAT, NLB, RDS, public
  IPs, EBS, Spot nodes).
- **Teardown:** delete the project namespaces first (they hold load-balancer and volume resources),
  then run `terraform destroy` in `envs/dev`. The bootstrap stack stays unless removed on purpose.
- **Root account:** set a budget alert and MFA on root, and don't use root day to day.

## 8. Secrets: where they live

- **Argo CD deploy key:** SSM `/minibricks/argocd/repo-ssh-key`, and in
  `bootstrap/terraform.tfstate`, which is local, chmod 600 and never committed.
- **App secrets** (DB URL, JWT, Fernet key): Kubernetes Secrets written by Terraform; EKS encrypts
  them with KMS.
- **Your AWS keys:** `~/.aws/credentials`, profile `minibricks`.
- **CI:** no stored AWS keys; GitHub OIDC assumes the CI roles.

## 9. Monitoring

The `monitoring` Argo CD app installs the `monitoring/` chart into the `monitoring` namespace, before the
platform (sync wave 1):

| Piece | What it does |
|---|---|
| Prometheus (`kps-prometheus`) | Scrapes nodes, kube-state-metrics, the API (`ServiceMonitor minibricks-api`) and every model endpoint (`PodMonitor minibricks-endpoints`, labels `project`, `endpoint`, `model_version` from the pod). 7 days on a 20 GiB gp3 volume on dev |
| Alertmanager | Platform alerts (`alerts/platform/`), plus each project's `AlertmanagerConfig`. The operator adds a namespace matcher to those, so a project's channel only gets its own alerts |
| Grafana | `/grafana`, org admins only. Traefik asks `GET /api/auth/verify-admin` and passes `X-MB-User`; a NetworkPolicy lets only Traefik reach Grafana. Dashboards come from `monitoring/dashboards/` |
| Loki | Logs for 7 days, single binary on a 10 GiB volume |
| Alloy | Tails every pod's log through the Kubernetes API and labels it with `namespace`, `project`, `run_id`, `endpoint`, `kind` |

How the pieces connect:
- **Project alert rules.** The API writes them as `PrometheusRule mb-alerts`, `AlertmanagerConfig mb-alerts`
  and `Secret mb-alert-targets` in the project's namespace. A failure to write them shows as `sync_error`
  on the rule.
- **Database gauges.** Runs, queue depth, machine load, endpoint readiness and drift scores are exported by
  the scheduler leader only, so they are never counted twice.
- **Drift.** The leader starts a `drift` run (image `monitor`) per ready endpoint every hour, once it has
  logged at least 30 rows in the last 24 hours. The run reads the inference Parquet files and the training
  dataset through presigned URLs and posts its scores and HTML report back.

Checks:

```bash
kubectl -n monitoring get pods
kubectl -n monitoring port-forward svc/kps-prometheus 9090    # then /targets and /alerts
kubectl -n proj-<slug> get prometheusrules,alertmanagerconfigs
kubectl -n minibricks logs deploy/minibricks-api | grep -i drift
```

On a cluster without the monitoring chart, leave `monitoring.enabled` off: pages still show job
statistics, drift reports and alert rules, and charts say metrics are unavailable.
