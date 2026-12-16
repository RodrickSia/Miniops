# MiniBricks: Functional Requirements & Architecture Spec

> A Databricks-style MLOps platform for **traditional ML and light CPU deep learning**.
> School final project, with **one week** to build it.
> Every requirement is tagged **[MVP]** (must be in the demo) or **[STRETCH]** (only if there is time left).
> Section 11 is the **Decision Log**: it gives the reason for each choice and the alternatives that were rejected.
>
> **Revision 2:** the platform runs on **Amazon EKS** with a multi-node managed node group instead of self-managed k3s,
> with no Ansible: Terraform creates everything, including ArgoCD. See D2, D3, D20 and D21.

---

## 0. Context

The platform provisions **notebooks, training runners, serving endpoints and environments** for ML teams. It covers the whole MLOps loop: data versioning → experiments → model registry → serving → monitoring. It also has to be a strong **DevOps** showcase: Terraform IaC, CI/CD with GitOps, monitoring, and a **distributed control plane** running on an EKS cluster with several worker nodes spread over three availability zones.

Users run work on three kinds of compute:
| Type | Who owns it | Setup |
|---|---|---|
| **Serverless (default)** | the platform | none: dependencies come preinstalled, like Databricks serverless |
| **BYO EC2** | the user's AWS account, provisioned with Terraform | pick an instance type |
| **BYO self-hosted** | the user's own machine | run a one-line agent install |

Users can also **monitor their own MLOps**: their jobs, endpoints, models, drift and machines, through dashboards and alert rules limited to their project.

**Main risk:** this scope is far larger than one week of work. The strategy is to **use managed and open-source parts** (EKS, JupyterLab, MLflow, DVC, Prometheus/Grafana/Loki, Evidently, ArgoCD) and write custom code only for the glue: the control-plane API, the scheduler, the runner agent, the UI and the CLI.

---

## 1. Architecture

### 1.1 Overview
```
                         Internet
                            │
                  ┌─────────▼──────────┐
                  │ AWS NLB (TCP 80/   │   ← AWS Load Balancer Controller
                  │        443)        │     (installed by Terraform)
                  └─────────┬──────────┘
                  ┌─────────▼──────────┐
                  │ Traefik (2 replicas)│
                  └─────────┬──────────┘
   ┌─────────────────────────────────────────────────────┐
   │ EKS control plane (AWS-managed, multi-AZ, etcd HA)   │
   └─────────────────────────────────────────────────────┘
        ┌───────────────────┼────────────────────┐   VPC, 3 AZs
        │  AZ-a             │ AZ-b               │ AZ-c
   ┌────▼─────┐        ┌────▼─────┐        ┌─────▼────┐
   │ t3.large │        │ t3.large │        │ t3.large │  managed node group (3..5)
   │  worker  │        │  worker  │        │  worker  │  platform services +
   └──────────┘        └──────────┘        └──────────┘  serverless runner pods
        │                    │                      │
   RDS PostgreSQL        S3 buckets            ECR registry
   (Multi-AZ in prod)    (artifacts, DVC,      (platform + env images)
                          TF state)

   BYO EC2 / self-hosted machines ──outbound HTTPS only──► NLB → API (agent protocol)
```

### 1.2 Distributed control plane (EKS across 3 AZs)
| Layer | Design | How it stays available |
|---|---|---|
| Kubernetes control plane | **Amazon EKS**: API servers and etcd run by AWS across 3 AZs | AWS keeps etcd quorum and replaces failed control-plane instances |
| Workers | **EKS managed node group** of 3 × t3.large (min 3, max 5), one subnet per AZ | the node group's ASG replaces failed nodes; pods are spread across AZs with topology spread constraints and PodDisruptionBudgets |
| Ingress | AWS **NLB** (created by the AWS Load Balancer Controller) → Traefik (2 replicas) | the NLB health-checks the Traefik pods |
| Workload identity | **EKS Pod Identity**: each platform service account gets its own IAM role | no AWS keys in the cluster |
| Platform API | stateless FastAPI, **≥2 replicas**, HPA on CPU | any replica can serve any request |
| Scheduler / reconcilers | run inside the API, with **leader election** through a Kubernetes `Lease` | exactly one active leader; another replica takes over in about 15 s |
| Run queue | PostgreSQL table, claimed with `SELECT … FOR UPDATE SKIP LOCKED` | safe with many API replicas and agents at once |
| Database | **Amazon RDS PostgreSQL Multi-AZ** (STRETCH alternative: CloudNativePG with 3 replicas) | automatic failover |
| Object storage | **Amazon S3** (artifacts, DVC remote, Loki chunks, Terraform state) | managed, 11 nines of durability |
| MLflow | stateless, 2 replicas, backend in RDS, artifacts in S3 | |
| Metrics | Prometheus with **2 replicas** (kube-prometheus-stack); STRETCH: Thanos or Mimir for deduplicated long-term storage in S3 | |
| Logs | Loki in simple-scalable mode, storing in S3 | |
| Alerting | Alertmanager, 3 replicas in a gossip cluster | |
| Secrets | Kubernetes Secrets with **EKS envelope encryption (KMS)**; the bootstrap secrets (database URL, signing keys) are written by Terraform, never committed to Git | |
| GitOps | ArgoCD (HA values), installed by Terraform; it reads the private repo through a read-only deploy key | |

All of this infrastructure is created by **Terraform** (no Ansible: there are no hand-managed servers to configure). Every platform service is deployed by **ArgoCD** from Git as **Helm charts**.

---

## 2. Functional Requirements

### FR-1 Identity & Access
- FR-1.1 [MVP] Sign up and sign in with username and password; sessions use JWTs.
- FR-1.2 [MVP] **One organization, several projects.** Roles are `admin` and `member`, given per project. Every resource belongs to a project.
- FR-1.3 [MVP] Personal API tokens for the CLI, the SDK and CI.
- FR-1.4 [STRETCH] OIDC login (GitHub or Google) through Keycloak or Dex; an audit log of every create, delete, deploy and promote action.

### FR-2 Compute Management
- FR-2.0 [MVP] **Serverless runners:** pods managed by the platform on the k3s worker nodes, using base images with dependencies preinstalled. Users choose only a size tier: `small` (1 vCPU/2 GB), `medium` (2/4), `large` (4/8).
  - A per-project namespace with a ResourceQuota, a LimitRange and a deny-by-default NetworkPolicy.
  - Per-project quotas: maximum concurrent runs and maximum CPU-hours per day. Runs over quota are queued.
  - Extra pip packages for each run (`requirements.txt` installed when the run starts, with a pip cache).
- FR-2.1 [MVP] **Register a self-hosted machine:** a one-time token and a one-line `docker run` command for the agent. The agent sends heartbeats and reports its specs.
- FR-2.2 [MVP] **Provision a BYO EC2 machine with Terraform** in the user's AWS account (Section 3).
- FR-2.3 [MVP] Machine lifecycle: `provisioning → online → busy → offline → terminated`; destroy runs `terraform destroy`.
- FR-2.4 [MVP] Machines carry **role labels**: `runner`, `serving`, `notebook`. Runs are scheduled only onto machines with a matching label.
- FR-2.5 [MVP] Each project stores an AWS **IAM role ARN** that the platform assumes, with an ExternalId. Terraform state is kept per machine in S3 with locking.
- FR-2.6 [STRETCH] Auto-stop idle EC2 machines; a per-project limit on the number of machines; spot instances.
- FR-2.7 [STRETCH] Worker nodes scale automatically with the depth of the serverless queue.

### FR-3 Environments
- FR-3.1 [MVP] Base images built by CI: `py311-sklearn` (sklearn, xgboost, lightgbm, pandas, mlflow, dvc) and `py311-torch-cpu` (torch CPU, onnxruntime).
- FR-3.2 [MVP] Custom environments from `requirements.txt` or `conda.yaml`. They are built as a Kaniko job and pushed to ECR, tagged with a content hash.
- FR-3.3 [MVP] Every run records the image digest it used.
- FR-3.4 [STRETCH] Trivy scan gate before an environment can be used.

### FR-4 ML Notebooks
- FR-4.1 [MVP] Start **JupyterLab** on serverless or BYO compute. The UI reaches it through an authenticated proxy in the control plane.
- FR-4.2 [MVP] The workspace persists across restarts: a PersistentVolume on serverless, a sync to S3 on BYO machines.
- FR-4.3 [MVP] `MLFLOW_TRACKING_URI`, S3 and DVC credentials are injected automatically, so `mlflow.autolog()` works with no setup.
- FR-4.4 [MVP] Idle notebooks are culled after a timeout.
- FR-4.5 [STRETCH] Turn a notebook into a scheduled job (papermill); Git integration.

### FR-5 Training Jobs & Pipelines
- FR-5.1 [MVP] A job is defined by: Git repo and ref (or an uploaded script), entrypoint, environment, compute target, resources, environment variables and secrets.
- FR-5.2 [MVP] Job lifecycle `queued → scheduled → running → succeeded|failed|cancelled`; jobs can be cancelled; logs stream live.
- FR-5.3 [MVP] Each job is linked to an MLflow run, a Git commit and a DVC data version.
- FR-5.4 [STRETCH] Hyperparameter sweeps (Optuna) fanned out over several runners.
- FR-5.5 [STRETCH] Pipelines as a DAG (prepare → train → evaluate → register) with cron schedules.
- FR-5.6 [STRETCH] Retry policy and timeouts.

### FR-6 Experiment Tracking & Model Registry
- FR-6.1 [MVP] Hosted MLflow, with experiments grouped by project.
- FR-6.2 [MVP] Compare runs (the MLflow UI, linked from the platform UI).
- FR-6.3 [MVP] Model registry with versions and the aliases `staging` and `production`.
- FR-6.4 [MVP] **Promotion gate:** a model reaches `production` only if its metric passes a threshold; every promotion is recorded.
- FR-6.5 [STRETCH] Model cards.

### FR-7 Data Version Control
- FR-7.1 [MVP] DVC with S3 as the remote; each project has its own prefix.
- FR-7.2 [MVP] Dataset catalog with versions, sizes and **lineage**: data version → run → model version → deployment.
- FR-7.3 [MVP] Upload a dataset through the UI or CLI; the platform creates the DVC version.
- FR-7.4 [STRETCH] Data validation (Pandera or Great Expectations) as a step.

### FR-8 Model Serving
- FR-8.1 [MVP] Deploy a registered model version as a REST endpoint (`POST /predict`), using MLflow pyfunc serving in a container, on serverless or BYO `serving` machines.
- FR-8.2 [MVP] Endpoints are protected by an API key, with health and readiness probes.
- FR-8.3 [MVP] Rolling update and **one-click rollback**.
- FR-8.4 [MVP] RPS, latency and error metrics sent to Prometheus.
- FR-8.5 [STRETCH] Canary or A/B traffic split; shadow deployment.
- FR-8.6 [STRETCH] Batch inference job.

### FR-9 User-facing MLOps Monitoring (users monitor their own work)
- FR-9.1 [MVP] A **project monitoring page** with embedded Grafana dashboards, filtered by the `project` label. Access is enforced through Grafana teams or a query proxy in the API. It shows:
  - Jobs: count, failure rate, duration, queue wait, CPU and RAM, quota used
  - Compute: health of the project's own machines
  - Endpoints: RPS, p50/p95/p99 latency, errors, prediction distribution for each version
  - Models: metric history and which version is live
- FR-9.2 [MVP] **Inference logging:** sampled inputs and predictions are written to S3 as Parquet, with optional masking of PII fields.
- FR-9.3 [MVP] **Drift detection:** a scheduled Evidently job compares recent inference data with the training dataset version. It writes a drift score per feature to Prometheus and saves an HTML report.
- FR-9.4 [MVP] **User-defined alert rules** (latency, errors, drift, job failure, machine offline). They are scoped to the project and sent to email or a Slack or Discord webhook.
- FR-9.5 [MVP] Project-scoped log search (Loki filtered by the `project` label).
- FR-9.6 [STRETCH] Live model performance computed from delayed ground-truth labels.
- FR-9.7 [STRETCH] A drift alert triggers a retraining job.
- FR-9.8 [STRETCH] Export a project's metrics to the user's own Prometheus or Grafana.

Metrics from BYO machines are **pushed** by the agent (remote_write). The API **adds the `project` and `machine` labels on the server side**, so a client cannot spoof another project's labels.

### FR-10 Platform Monitoring (operators)
- FR-10.1 [MVP] Prometheus scrapes the k3s nodes, etcd, the platform services and the serving pods.
- FR-10.2 [MVP] Grafana dashboards: cluster and etcd health, node and ASG status, API and scheduler, queue depth, the BYO fleet.
- FR-10.3 [MVP] Loki and Promtail for all logs.
- FR-10.4 [MVP] Alerts: k3s server down, etcd without quorum, node NotReady, API 5xx, queue backlog, disk > 85%, RDS failover.
- FR-10.5 [STRETCH] OpenTelemetry tracing (Tempo); cost dashboard.

### FR-11 CI/CD for the Platform
- FR-11.1 [MVP] GitHub Actions on each PR: ruff/eslint, pytest, `terraform fmt/validate`, tflint, `helm lint`, Docker build, Trivy scan.
- FR-11.2 [MVP] On merge to `main`: build and push images tagged with the Git SHA → bump the tag in `deploy/` → ArgoCD syncs.
- FR-11.3 [MVP] `dev` and `prod` environments, separated by values files or namespaces; promotion happens through a PR.
- FR-11.4 [MVP] Terraform workflow: `plan` on PR (as a comment), `apply` on merge after manual approval. GitHub OIDC is used to access AWS, so there are no long-lived keys.
- FR-11.5 [STRETCH] Progressive delivery with Argo Rollouts.

### FR-12 CI/CD for Users' ML Projects
- FR-12.1 [MVP] A template repo: on push, the workflow submits a training job through the CLI, waits for it, and comments the metrics on the PR.
- FR-12.2 [MVP] On merge, if the gate passes: register the model and deploy it automatically to staging. Promotion to prod needs manual approval.

### FR-13 Interfaces
- FR-13.1 [MVP] Web UI: projects, compute, environments, notebooks, jobs, datasets, models, deployments, monitoring.
- FR-13.2 [MVP] REST API with OpenAPI documentation.
- FR-13.3 [MVP] CLI: `mb login | compute | job | model | deploy`. [STRETCH] Python SDK.

### FR-14 Secrets
- FR-14.1 [MVP] Project secrets are encrypted at rest, injected as environment variables and never logged.
- FR-14.2 [STRETCH] Vault or AWS Secrets Manager as the secrets backend.

---

## 3. Runner Provisioning Design

### 3.1 One scheduler, two backends
```
            ┌───────── API: Run queue (RDS Postgres) ─────────┐
            │      (leader-elected scheduler, N replicas)      │
   KubernetesBackend                                   AgentBackend
   (serverless)                               (BYO EC2 + BYO self-hosted)
   creates k8s Job/Pod                        agent long-polls, claims a run,
   in proj-<id> namespace                     docker run on its own machine
```
BYO EC2 and BYO self-hosted use the **same agent**. EC2 only adds a Terraform lifecycle in front.

### 3.2 Serverless
- The scheduler creates a Kubernetes **Job** (batch) or **Pod/Deployment** (notebook, serving) with requests and limits taken from the size tier.
- **Fast starts:** a DaemonSet pre-pulls the base images onto every worker node, so a pod starts in about 2–5 s.
- Isolation: a namespace per project, a ResourceQuota, a NetworkPolicy that allows only the API, MLflow and S3, no access to the Kubernetes API, and no host mounts.
- Capacity: the worker ASG. STRETCH: cluster-autoscaler, or a rule in the API ("queue > N for 2 min → increase desired capacity").

### 3.3 BYO EC2
1. The user deploys a ready-made CloudFormation or Terraform snippet that creates an **IAM role** in their account. The role trusts the platform's account, requires an `ExternalId`, and has least-privilege EC2/VPC permissions. The user saves the role ARN in the project.
2. `POST /compute {type: ec2, ...}` → a `Machine` row (`provisioning`) and a one-time registration token are created.
3. The API starts a **Kubernetes Job running the `terraform` container** with the `compute-node` module:
   - backend: S3 with key `machines/<id>.tfstate` and S3-native locking (`use_lockfile`)
   - the provider assumes the user's role
   - resources: an egress-only security group, an instance profile, the EC2 instance, and user-data that installs Docker and the agent with the token
4. The Job's outputs are written to the `Machine` row. The agent registers itself → status `online`.
5. Destroy means a Job runs `terraform destroy`. If `apply` fails, the platform runs `destroy` and shows the error. A reconciler fixes machines stuck in a transitional state.
6. STRETCH: auto-stop idle machines and start them again when a run is queued for them.

### 3.4 BYO self-hosted
- The user runs `docker run -d --restart=always -v /var/run/docker.sock:/var/run/docker.sock minibricks/agent --url … --token …` (or an install script that sets up a systemd unit).
- The only requirements are Docker and outbound HTTPS. The trust model is the same as GitHub self-hosted runners; document this.

### 3.5 Agent protocol
| Endpoint | Purpose |
|---|---|
| `POST /agent/v1/register` | exchange the one-time token for a long-lived agent token, and report specs and labels |
| `POST /agent/v1/heartbeat` (every 15 s) | liveness check; after 3 missed heartbeats the machine is `offline` and its runs are re-queued |
| `GET /agent/v1/claim` (long-poll 30 s) | atomically claim a matching run (`FOR UPDATE SKIP LOCKED`) |
| `POST /agent/v1/runs/{id}/logs` | stream container logs |
| `POST /agent/v1/runs/{id}/status` | state and exit code |
| `POST /agent/v1/metrics` | Prometheus remote_write (node-exporter, cAdvisor) |

- Serving on BYO machines: the agent opens a **reverse tunnel** to the gateway, so endpoints work behind NAT. If time runs out, fall back to an open port with a security group locked to known IPs.

---

## 4. Non-Functional Requirements
- **Availability:** losing any single worker node or one AZ does not cause an outage; the EKS control plane is managed across AZs by AWS. RDS fails over to the standby automatically (Multi-AZ in prod).
- **Scalability:** API replicas scale out; the worker ASG scales; the queue supports concurrent claimers.
- **Security:** BYO agents connect outbound only over TLS and each has its own token that can be revoked; runs execute in containers with resource limits and no privileged mode; IAM is least-privilege with AssumeRole and ExternalId; GitHub OIDC is used instead of static keys.
- **Reproducibility:** every model can be traced to a Git commit, a DVC hash, an image digest and its parameters.
- **Performance targets:** scheduling latency < 10 s; serverless pod start < 10 s; serving p95 < 200 ms for a sklearn model.
- **Backups:** RDS automated snapshots; S3 versioning; the EKS control plane (etcd) is backed up by AWS, and all cluster state is reproducible from Git.
- **Cost (dev, us-east-1):** EKS control plane $2.40, three Spot workers $1.90–2.90 (on-demand t3.large: $5.99), one NAT gateway $1.08, NLB $0.54, RDS db.t4g.micro with storage $0.46, four public IPv4 addresses $0.48, EBS $0.63: roughly **$7.50–8.50 per day** on Spot, $11.60 on demand. Run `terraform destroy` when you are not demoing.
- **IaC:** no resources are created by hand in the AWS console.

---

## 5. Things That Were Missing From the Original Idea
1. How self-hosted and BYO machines connect back: a pull-based agent with outbound-only connections.
2. Experiment tracking and a model registry (MLflow). Serving needs a model source to deploy from.
3. Reproducible environments and images.
4. Auth, RBAC, project isolation and secrets.
5. Handling AWS credentials (AssumeRole) and Terraform state.
6. Cost controls (auto-stop, quotas, destroy).
7. CI/CD for ML models, in addition to CI/CD for the platform.
8. User-facing monitoring (scoped by project), separate from operator monitoring; push-based metrics from BYO machines.
9. Isolation and quotas for serverless runs.
10. Lineage from data to deployment.
11. Rollback, gated promotion and alerting.
12. A CLI/API, so CI can call the platform.
13. **Distributed control plane:** HA etcd, leader election, a stateless API, managed state (RDS and S3).

---

## 6. Repo Layout
```
minibricks/
├── api/                 # FastAPI: auth, projects, scheduler, k8s backend, agent protocol
├── agent/               # runner agent (Python, or Go as a stretch goal)
├── ui/                  # React or Streamlit
├── cli/                 # `mb` CLI (Typer)
├── images/              # base env + serving Dockerfiles
├── infra/terraform/
│   ├── modules/
│   │   ├── network/          # VPC, 3 AZ subnets, NAT
│   │   ├── eks/              # EKS cluster, managed node group, add-ons
│   │   ├── data/             # RDS, S3 buckets, ECR
│   │   ├── platform/         # Pod Identity roles, LB controller, ArgoCD, deploy key, bootstrap secrets
│   │   └── compute-node/     # BYO EC2 runner (run by the platform)
│   ├── bootstrap/            # state bucket, GitHub OIDC provider, CI roles
│   └── envs/{dev,prod}/
├── deploy/
│   ├── helm/minibricks/      # api, ui, scheduler, image pre-puller
│   └── argocd/               # app-of-apps: mlflow, kube-prometheus-stack, loki, sealed-secrets
├── monitoring/{dashboards,alerts}/
├── templates/ml-project/     # users' ML repo template with GitHub Actions
├── .github/workflows/        # ci.yml, release.yml, terraform.yml
└── SPEC.md
```

---

## 7. One-Week Schedule (MVP)
| Day | Deliverable |
|---|---|
| 1 | Terraform: network, an EKS cluster with a 3-node managed node group, LB controller, RDS, S3, ECR. ArgoCD installed by Terraform, then MLflow, Traefik and the platform chart deployed through GitOps |
| 2 | API: auth, projects, run queue, leader-elected scheduler; **serverless backend** (Job per run, namespace per project, quotas, image pre-pull) |
| 3 | Agent (register, heartbeat, claim, docker run, logs, metrics); Terraform `compute-node` run by a Kubernetes Job; an EC2 machine joins automatically |
| 4 | Training jobs ↔ MLflow; DVC and dataset catalog; notebooks with the authenticated proxy |
| 5 | Model registry and promotion gate; serving, rollout and rollback; inference logging |
| 6 | User monitoring (scoped dashboards, Evidently drift, user alert rules); CI/CD workflows; ML template repo |
| 7 | UI polish, a chaos test (kill a k3s server), end-to-end demo, README, diagram, slides |

**Cut order if you fall behind:** UI polish → CLI (keep Swagger) → custom environments → reverse tunnel for BYO serving → RDS Multi-AZ (use single-AZ) → 3 worker nodes (use 2, but explain the HA design).

---

## 8. Verification (the demo script is the acceptance test)
1. `terraform apply` → the EKS cluster is Active, 3 worker nodes Ready in 3 AZs, every ArgoCD app Healthy.
2. With no setup, run a notebook and a job on **serverless small** → it starts in seconds.
3. Register a laptop as a self-hosted machine → it shows `online`.
4. Provision a t3.small **BYO EC2** machine from the UI → Terraform Job → it comes online automatically.
5. Upload a dataset → a DVC version is created.
6. Train in a notebook with `mlflow.autolog()`, then as a job on EC2 → the runs appear in MLflow with lineage.
7. Register the model → it passes the gate → deploy it → `curl /predict` works.
8. Deploy v2, then roll back to v1.
9. Push to the template repo → CI trains, comments metrics and deploys to staging.
10. Project user: the monitoring page shows only their own resources; send shifted data → the drift score rises → their alert fires. Another project's user cannot see any of it.
11. **Chaos test:** terminate the worker node that runs the scheduler leader → the API keeps serving, the leader fails over to another replica, the node group replaces the worker, and an operator alert fires.
12. Stop the agent → the machine shows `offline` and the alert fires.
13. `terraform destroy` → everything is cleaned up.

---

## 9. Out of Scope
GPU workloads, distributed training (Spark, Horovod), multi-tenant billing, a feature store, LLM serving, multi-cloud (GCP/Azure).

---

## 10. Tech Stack Summary
| Concern | Choice |
|---|---|
| IaC | Terraform (no Ansible) |
| Orchestration | Amazon EKS, managed node group across 3 AZs |
| Packaging | Helm charts, deployed by ArgoCD |
| GitOps / CI | ArgoCD / GitHub Actions |
| API / UI / CLI | FastAPI / React or Streamlit / Typer |
| DB / storage / registry | RDS PostgreSQL / S3 / ECR |
| Notebooks | JupyterLab |
| Tracking + registry | MLflow |
| Data versioning | DVC |
| Serving | MLflow pyfunc container |
| Model monitoring | Evidently |
| Observability | Prometheus, Grafana, Loki, Alertmanager |
| Secrets | EKS envelope encryption (KMS), Terraform-written bootstrap secrets, Fernet for project secrets |
| Image build / scan | Kaniko / Trivy |

---

## 11. Decision Log (why each choice was made)

Format: **Decision** → *Why* → *Alternatives rejected (and why)* → *Trade-off you accept*.

### D1. Tenancy: one organization with several projects
- **Why:** shows RBAC and isolation, the core security story, without building billing or org management.
- **Rejected:** multi-tenant SaaS (needs billing, metering and strong isolation between customers: weeks of work); a single team (no access control to demo).
- **Trade-off:** isolation is based on namespaces, not hard multi-tenancy.

### D2. Control plane on Amazon EKS (revised: was k3s)
- **Why:** Kubernetes provides scheduling, self-healing, rolling updates, HPA and namespaces, which supply the serverless isolation for free. **EKS** runs the API servers and etcd for us across three AZs, upgrades are one Terraform change, and it integrates natively with IAM (Pod Identity), NLBs (AWS Load Balancer Controller) and EBS volumes. It is also what production MLOps platforms on AWS actually run on.
- **Rejected:** **k3s on EC2** (the original choice: cheaper, but we would operate etcd, certificates, upgrades and node bootstrap ourselves, which needs configuration management such as Ansible and takes time away from the platform); **Docker Compose** (no multi-node scheduling or self-healing); **Nomad** (smaller ecosystem of Helm charts and operators).
- **Trade-off:** the control plane costs $0.10 per hour (about $2.40 per day), and the etcd/consensus layer is managed by AWS rather than demonstrated by us. The HA story moves to the workload layer: several worker nodes, replicated stateless services, leader election and a node-failure chaos test.

### D3. Multi-node, multi-AZ worker pool: an EKS managed node group of 3 × t3.large (revised)
- **Why:** three nodes in three AZs survive the loss of a node or a whole AZ. A managed node group replaces failed nodes, drains nodes during upgrades and needs no hand-written bootstrap. t3.large (2 vCPU, 8 GiB, 35 pods per node with the VPC CNI) fits the platform services plus a few serverless runs; t3.medium is limited to 17 pods per node, which the platform alone would nearly fill.
- **Rejected:** a single node (no fault tolerance); Spot for prod (a reclaimed node in the middle of a demo hurts more than it saves); Fargate (no DaemonSets, so no image pre-puller and slower cold starts); Karpenter (better bin-packing, but more moving parts than a fixed pool needs).
- **Trade-off:** about $6 per day for on-demand nodes, plus cross-AZ data transfer.
- **Revision:** dev now runs the node group on Spot (`node_capacity_type = "SPOT"` with seven interchangeable 2 vCPU / 8 GiB types) to stretch the credits: $2–3 a day for the nodes instead of $6. A reclaimed node is drained and replaced within minutes, which the replicated API and its disruption budget absorb. Before a demo, `node_capacity_type = "ON_DEMAND"` restores predictability (it replaces the node group); prod stays on demand.

### D4. Stateless API with leader election for the scheduler
- **Why:** any API replica can handle a request, so you can scale out and survive node loss. Tasks that must run only once (the scheduler loop, reconcilers, the drift cron) take a **Kubernetes `Lease`**, so exactly one replica runs them and another takes over within seconds if it dies.
- **Rejected:** a single scheduler pod (a single point of failure); running the scheduler on every replica (it would double-schedule runs).
- **Trade-off:** failover takes a few seconds (the lease TTL).

### D5. Run queue in PostgreSQL (`SKIP LOCKED`), not Kafka, RabbitMQ or Redis
- **Why:** the run state already lives in Postgres. `SELECT … FOR UPDATE SKIP LOCKED` gives safe concurrent claiming across API replicas and agents, inside the same transaction that updates the run. That means one less distributed system to run and no dual-write consistency bugs.
- **Rejected:** RabbitMQ or Kafka (another HA cluster to operate; too much for hundreds of runs per day); Redis (persistence and HA add complexity).
- **Trade-off:** it does not scale to millions of messages per second, which this platform does not need.

### D6. Managed state: RDS and S3, not self-hosted Postgres or MinIO
- **Why:** state is the hardest part to make distributed. Moving it to managed services gives Multi-AZ failover and 11 nines of durability, and keeps the cluster itself **stateless**, so nodes are disposable.
- **Rejected:** Postgres inside the cluster (CloudNativePG works, but you would have to run replication, backups and failover yourself); MinIO distributed mode (needs at least 4 nodes with disks).
- **Trade-off:** some AWS lock-in and cost. MinIO stays an option for a fully self-hosted install, because the S3 API is the same.

### D7. Three compute types: serverless, BYO EC2, BYO self-hosted
- **Why:** serverless gives users a Databricks-like experience with no setup. BYO EC2 lets users bring their own AWS budget and data locality. Self-hosted covers on-prem or lab machines.
- **Trade-off:** two execution backends to maintain (this is reduced by D9).

### D8. Serverless = a Kubernetes Job per run with pre-pulled images, not a pool of idle pods
- **Why:** most of a pod's cold start is **pulling the image**. Once the images are cached on every node by a pre-puller DaemonSet, a new pod starts in about 2–5 s, which feels serverless. A Job per run gives a clean isolation boundary and automatic cleanup.
- **Rejected:** a pool of idle pods that claim work (faster, about 1 s, but needs a work-claiming protocol inside pods and leaves state behind between runs); Knative or OpenFaaS (built for HTTP functions, not long training jobs).
- **Trade-off:** a few seconds of startup and the time to install extra pip packages.

### D9. BYO compute uses a pull-based agent with outbound connections only
- **Why:** self-hosted machines are often behind NAT or a firewall; EC2 machines live in another AWS account. With outbound HTTPS only, **no inbound ports, VPN or cross-account networking** are needed. This is the same model as GitHub Actions and GitLab runners. The same agent serves both EC2 and self-hosted machines.
- **Rejected:** joining machines to k3s as nodes (needs networking between nodes across NAT and accounts, and gives users' machines access to the cluster); SSH or Ansible push from the platform (needs inbound SSH and storing SSH keys); a cloud-only API such as SSM (does not work for self-hosted machines).
- **Trade-off:** you write and maintain the agent; log and metric delivery is push-based.

### D10. Terraform runs as a Kubernetes Job, with one state file per machine
- **Why:** a Job is isolated, retryable and observable, and does not block the API. One state file per machine means a failed or destroyed machine cannot corrupt the others, and destroying a machine is one command. The S3 backend with S3-native locking (`use_lockfile`, which replaced DynamoDB locking in Terraform 1.10+) prevents concurrent applies.
- **Rejected:** Terraform inside the API process (blocks the process; crashes leave locks behind); one state file per project (one bad apply affects every machine in the project); calling boto3 directly (loses the IaC story the course wants and loses drift detection).
- **Trade-off:** a Terraform run is slower than an API call (about 1–2 min for each machine).

### D11. Access to the user's AWS account through AssumeRole with ExternalId, not access keys
- **Why:** no long-lived secrets are stored, credentials are short-lived, users can revoke access at any time by deleting the role, and ExternalId prevents the confused-deputy attack. This is the industry pattern (Datadog, Databricks).
- **Rejected:** storing access keys (they leak, rarely get rotated, and are often over-privileged).
- **Trade-off:** onboarding takes one more step (deploying the role snippet).

### D12. MLflow for tracking and the registry
- **Why:** it is the open-source standard, works well with sklearn, XGBoost and LightGBM through `autolog`, includes a registry with aliases, and provides pyfunc serving for free.
- **Rejected:** Weights & Biases (SaaS, closed); Kubeflow (very heavy); building your own (no time).
- **Trade-off:** MLflow has weak access control of its own, so the API keeps projects separate (one experiment prefix per project, access checked in the UI and API).

### D13. DVC for data versioning
- **Why:** Git-native: the data version is just a commit, which gives lineage for free. It stores data in S3 and is lightweight.
- **Rejected:** LakeFS (another server to run; more than needed for small datasets); Delta Lake (Spark-centric).
- **Trade-off:** the dataset catalog has to be built by reading DVC metadata.

### D14. Serving with MLflow pyfunc containers, on Kubernetes Deployments or BYO machines
- **Why:** one artifact format, from training straight to serving; no conversion step. Kubernetes Deployments give rolling updates and rollback for free.
- **Rejected:** KServe or Seldon (heavy: they need Istio or Knative); BentoML (good, but another packaging step). Both are possible STRETCH upgrades.
- **Trade-off:** fewer advanced features (no built-in batching or canary).

### D15. Monitoring: Prometheus + Grafana + Loki, plus Evidently for ML
- **Why:** the CNCF standard; kube-prometheus-stack installs everything with one Helm chart; Grafana teams and label filters make **project-scoped views for users** possible. Evidently handles ML-specific drift that infrastructure metrics cannot show.
- **Rejected:** ELK (too heavy on memory for t3 nodes); a SaaS product such as Datadog (cost, and less to learn).
- **Trade-off:** Prometheus HA needs deduplication (Thanos or Mimir is a stretch goal).

### D15a. How monitoring was built (revised details of D15 and FR-9)
- **Alloy instead of Promtail:** Promtail is end-of-life. Alloy reads pod logs through the Kubernetes API,
  so it runs as one Deployment and needs no host mounts.
- **Project views through the API, not Grafana teams:** the Monitoring page draws its own charts from fixed
  PromQL and LogQL templates. The API always puts the project's namespace into the query, and names users
  pass in (endpoint, run, kind) must match a strict pattern. Grafana stays for org admins (operators).
- **Loki on a filesystem volume** on dev, not S3: one replica is enough at this scale, and it is one bucket
  policy fewer. Prod can move it to S3 with the chart's values.
- **Alert rules as Prometheus Operator objects** in the project's namespace, written by the API. Alertmanager
  matches each project's channels on that namespace, so a project cannot route another's alerts.
- **Drift as a platform job:** an hourly run of the `monitor` image (Evidently) per endpoint, against the
  dataset version the model was trained on. Endpoints log a sample of requests as Parquet, with PII
  columns hashed before they leave the pod.

### D15b. Canary releases of the API with Argo Rollouts (FR-11.5)
- **Why:** the API is where a bad release hurts most (every page and every run goes through it). A canary
  shows the new version to a third of the requests first, and Prometheus, now in the cluster anyway,
  decides whether it goes further. An abort needs no human.
- **How:** a basic canary without a traffic router (the split follows the pod count), background analysis
  of the new pods (5xx share, p95 latency, restarts) plus smoke requests through a canary-only Service,
  so the analysis has traffic to judge on a quiet cluster.
- **Rejected:** blue-green (doubles the API for the release, and the switch is all at once); routing by
  weight through Traefik (finer splits, but more moving parts for 2–3 replicas).
- **Trade-off:** with 2–3 replicas the steps are coarse (one pod, then two); the UI is not a canary
  because two builds side by side break asset loading.

### D16. Separate monitoring for users and operators; BYO metrics are pushed and labeled on the server
- **Why:** users care about *their* jobs, endpoints and drift; operators care about the cluster. The platform cannot scrape machines behind NAT, so the agent pushes. **The API adds the `project` label on the server**, because a client-supplied label could be faked to pollute or read another project's data.
- **Trade-off:** the API acts as a metrics gateway, which adds load (fine at this scale).

### D17. GitOps with ArgoCD and CI with GitHub Actions
- **Why:** Git is the single source of truth. ArgoCD detects and corrects drift and gives easy rollback (`git revert`). CI only builds and pushes images; it never needs cluster credentials, which is a security win.
- **Rejected:** `kubectl apply` or `helm upgrade` from CI (the CI system holds cluster admin credentials; there is no drift detection); Flux (equally valid, but ArgoCD's UI is better for the demo).

### D18. GitHub OIDC to AWS for Terraform CI
- **Why:** no static AWS keys in GitHub secrets; credentials last about 1 hour and are limited to a repo and branch.
- **Rejected:** IAM user access keys in GitHub secrets.

### D19. Focus on CPU only (traditional ML and light deep learning)
- **Why:** it matches the target workload, keeps instances cheap (t3/c6i), and removes GPU drivers, device plugins and CUDA images from the scope.
- **Trade-off:** the platform cannot train large deep learning models. That is documented as out of scope.

### D20. Terraform installs ArgoCD and the cluster add-ons; no Ansible
- **Why:** with EKS and managed node groups there are no servers to configure by hand, so configuration management adds nothing. Terraform creates the cluster, then installs the pieces that need AWS identities (AWS Load Balancer Controller, EBS CSI driver, ArgoCD with its repository credentials and the root app-of-apps). From there **ArgoCD owns every in-cluster application** (Traefik, MLflow, the platform chart), so day-2 changes are Git commits.
- **Rejected:** Ansible playbooks (nothing to configure: nodes come from an EKS-optimized AMI); installing every chart from Terraform (no drift correction, and every app change would need a Terraform apply).
- **Trade-off:** two tools own different layers; the boundary is documented: Terraform stops at "ArgoCD is running and points at Git".

### D21. EKS Pod Identity for workload IAM, scoped by namespace session tags
- **Why:** each platform service account (API, MLflow, Kaniko, Terraform runner) maps to its own least-privilege IAM role with no keys in the cluster. Runner pods in project namespaces share one runner role whose S3 policy uses the `kubernetes-namespace` session tag, so a run can only reach its own project's S3 prefix.
- **Rejected:** IRSA (needs an OIDC provider and per-role trust policy edits; Pod Identity is the newer, simpler mechanism); node instance-profile permissions (every pod would get every permission).
- **Trade-off:** the API must create a Pod Identity association whenever it creates a project namespace.

### D22. The public entry point is a Terraform-owned NLB bound to Traefik with a TargetGroupBinding
- **Why:** Terraform creates the load balancer and its target group, so the platform URL (the NLB's DNS name) is known within the same apply and can be passed to the API, MLflow's allowed hosts and agents. Traefik's Service stays a ClusterIP; the AWS Load Balancer Controller registers its pods directly (IP targets) through a TargetGroupBinding that Argo CD deploys. `terraform destroy` removes the load balancer, because nothing in the cluster owns it.
- **Rejected:** a `type: LoadBalancer` Service (the URL exists only after Argo CD syncs, so it needs a second apply, and a forgotten Service leaves a load balancer behind after destroy); an ALB Ingress (a second routing layer next to Traefik's IngressRoutes and ForwardAuth).
- **Trade-off:** HTTP only until a domain and an ACM certificate are added; the node security group needs a rule for the load balancer, which Terraform adds.
