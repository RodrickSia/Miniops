# MiniBricks on AWS: the DevOps setup, explained

This guide explains, in plain words, how MiniBricks runs on AWS. It covers what was set up, why, how the
pieces fit together, how the platform grows and shrinks with load (elasticity), and how to work with the
Kubernetes cluster (EKS) yourself. Each section ends with links to the official documentation or a
tutorial for that topic.

It is written for someone who knows some programming but is new to cloud and DevOps. For the shorter
operator's version (commands, troubleshooting, secrets), see [DEVOPS_GUIDE.md](DEVOPS_GUIDE.md).

**Contents**

1. [The big picture](#1-the-big-picture)
2. [Words you will meet](#2-words-you-will-meet)
3. [What runs on AWS, piece by piece](#3-what-runs-on-aws-piece-by-piece)
4. [How it was set up, step by step](#4-how-it-was-set-up-step-by-step)
5. [EKS: what it is and how to use it](#5-eks-what-it-is-and-how-to-use-it)
6. [Elasticity: how MiniBricks scales](#6-elasticity-how-minibricks-scales)
7. [How a change reaches the cluster: CI/CD and GitOps](#7-how-a-change-reaches-the-cluster-cicd-and-gitops)
8. [Security practices](#8-security-practices)
9. [Monitoring](#9-monitoring)
10. [Cost and teardown](#10-cost-and-teardown)
11. [What is not done yet](#11-what-is-not-done-yet)
12. [A learning path](#12-a-learning-path)
13. [Where each thing lives in the code](#13-where-each-thing-lives-in-the-code)

---

## 1. The big picture

MiniBricks is a web platform for machine learning work (notebooks, training jobs, datasets, models, model
endpoints). On AWS it runs like this:

```
                        Internet
                           │
                           ▼
              ┌─────────────────────────┐
              │  Network Load Balancer  │   the public URL (port 80)
              └────────────┬────────────┘
                           │
   ┌───────────────────────┼──────────── VPC 10.40.0.0/16, 3 Availability Zones ───────────┐
   │                       ▼                                                               │
   │   ┌────────────────────── EKS cluster "minibricks-dev" ───────────────────────┐       │
   │   │  3 worker nodes (EC2 Spot), one per Availability Zone                     │       │
   │   │                                                                           │       │
   │   │  traefik       ─ routes /, /api, /mlflow, /grafana to the right service   │       │
   │   │  minibricks    ─ API, UI, MLflow                                          │       │
   │   │  proj-<name>   ─ one namespace per project: jobs, notebooks, endpoints    │       │
   │   │  monitoring    ─ Prometheus, Grafana, Loki, Alertmanager                  │       │
   │   │  argocd        ─ keeps the cluster in line with Git                       │       │
   │   │  argo-rollouts ─ canary releases of the API                               │       │
   │   └───────────────────────────────────────────────────────────────────────────┘       │
   │                │                              │                                       │
   │                ▼                              ▼                                       │
   │      RDS PostgreSQL (database)       S3 buckets (files, datasets, models)             │
   └───────────────────────────────────────────────────────────────────────────────────────┘

   ECR (container images)   ◀── built and pushed by `make push` or GitHub Actions
   GitHub repository        ◀── Argo CD reads it and applies what it says
```

Four tools share the work. Each has one job:

| Tool | Its job | In one sentence |
|---|---|---|
| **Terraform** | Creates the AWS resources | "Build me a network, a cluster, a database and buckets." |
| **Helm** | Packages the app for Kubernetes | "This is how MiniBricks runs: these pods, services and settings." |
| **Argo CD** | Deploys from Git (GitOps) | "Make the cluster match what the Git repository says, always." |
| **GitHub Actions** | Tests and builds | "Check every change, build the images, update the image tag in Git." |

**The one rule to remember:** infrastructure changes go through Terraform; application and cluster
changes go through Git, and Argo CD applies them. Nobody changes the cluster by hand with `kubectl apply`.

---

## 2. Words you will meet

| Word | Plain meaning |
|---|---|
| **Region / Availability Zone (AZ)** | A region is a group of AWS data centres in one area (we use `us-east-1`, Virginia). An AZ is one separate data centre inside it. Spreading over 3 AZs means one data centre failing does not take the platform down. |
| **VPC** | Your own private network inside AWS. |
| **Public / private subnet** | Parts of the VPC. Public subnets can be reached from the internet (only the load balancer lives there). Private subnets cannot (the nodes and database live there). |
| **NAT gateway** | Lets machines in private subnets reach the internet (to download images, for example) without the internet being able to reach them. |
| **EC2** | AWS virtual machines. |
| **Spot instance** | Spare EC2 capacity sold at a big discount (often about 60–70% cheaper). AWS can take it back with two minutes' warning. |
| **Container / image** | An image is a packaged app with everything it needs; a container is a running copy of it. |
| **ECR** | AWS's private store for container images. |
| **Kubernetes (K8s)** | Software that runs containers across many machines, restarts them when they crash and spreads them out. |
| **EKS** | Kubernetes run by AWS. AWS manages the "brain" (control plane); we provide the worker machines (nodes). |
| **Node** | One worker machine (an EC2 instance) in the cluster. |
| **Pod** | The smallest thing Kubernetes runs: one or more containers together. A training job is a pod; each API copy is a pod. |
| **Namespace** | A folder for Kubernetes objects. Each MiniBricks project gets its own (`proj-<name>`). |
| **Deployment / Rollout** | Keeps N copies (replicas) of a pod running and replaces them safely on updates. A Rollout is the Argo Rollouts version, which adds canary releases. |
| **Service / Ingress** | A Service gives a group of pods one stable address. Ingress (here Traefik) routes outside web traffic to Services by URL path. |
| **Replica** | One copy of a pod. Two replicas of the API means two API pods. |
| **HPA** | Horizontal Pod Autoscaler: adds or removes replicas based on CPU use. |
| **Helm chart** | A template package for Kubernetes objects, filled in with a values file. |
| **GitOps** | The cluster's desired state lives in Git; a tool (Argo CD) keeps the real cluster matching it. |
| **Canary release** | Send a new version to a small share of traffic first, check it is healthy, then send it the rest. |
| **IAM role / policy** | AWS permissions. A role is an identity that something (a pod, CI) can take on; policies say what it may do. |
| **Terraform state** | Terraform's record of what it has created, kept in an S3 bucket. |

---

## 3. What runs on AWS, piece by piece

| AWS service | What MiniBricks uses it for | Settings on dev | Code |
|---|---|---|---|
| **VPC** | Private network | `10.40.0.0/16`; 3 public and 3 private subnets, one of each per AZ | `infra/terraform/modules/network` |
| **NAT gateway** | Internet access for private subnets | One shared NAT gateway (cheaper; prod would use one per AZ) | `modules/network` |
| **S3 VPC endpoint** | Pods reach S3 without going through the NAT | Gateway endpoint (free) | `modules/network` |
| **EKS** | The Kubernetes cluster | Kubernetes 1.37, cluster `minibricks-dev` | `modules/eks` |
| **EC2 (managed node group)** | Worker nodes | 3 Spot nodes (2 vCPU / 8 GiB each), 7 allowed instance types, min 3 / max 5 | `modules/eks`, `envs/dev/terraform.tfvars` |
| **EBS** | Disks for nodes and for pods that keep data (Prometheus, Loki, notebooks) | gp3, encrypted | EBS CSI add-on in `modules/eks` |
| **RDS PostgreSQL** | MiniBricks' database (users, projects, runs, models) | `db.t4g.micro`, single AZ, 1 day of backups | `modules/data` |
| **S3** | Files | Buckets `artifacts` (code, MLflow models), `data` (datasets), `machines` (Terraform state of BYO machines); encrypted, no public access | `modules/data` |
| **ECR** | Container images | One repository per image, shared by dev and prod; old images expire | `infra/terraform/bootstrap` |
| **Network Load Balancer** | The public URL | Port 80, forwards to Traefik | `modules/platform/ingress.tf` |
| **IAM** | Permissions | One small role per service, no long-lived keys in the cluster | `modules/platform/iam.tf`, `bootstrap` |
| **KMS** | Encrypts Kubernetes Secrets | One key for the cluster | `modules/eks` |
| **SSM Parameter Store** | Holds Argo CD's read-only GitHub deploy key | One SecureString parameter | `bootstrap` |
| **CloudWatch Logs** | EKS control plane logs | 7 days | `modules/eks` |

**Read more:**
[VPC NAT gateways](https://docs.aws.amazon.com/vpc/latest/userguide/vpc-nat-gateway.html) ·
[S3 gateway endpoints](https://docs.aws.amazon.com/vpc/latest/privatelink/vpc-endpoints-s3.html) ·
[RDS for PostgreSQL](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/CHAP_PostgreSQL.html) ·
[S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/Welcome.html) ·
[ECR](https://docs.aws.amazon.com/AmazonECR/latest/userguide/what-is-ecr.html) and its
[lifecycle policies](https://docs.aws.amazon.com/AmazonECR/latest/userguide/LifecyclePolicies.html) ·
[Network Load Balancer](https://docs.aws.amazon.com/elasticloadbalancing/latest/network/introduction.html) ·
[SSM Parameter Store](https://docs.aws.amazon.com/systems-manager/latest/userguide/systems-manager-parameter-store.html) ·
[AWS Well-Architected Framework](https://docs.aws.amazon.com/wellarchitected/latest/framework/welcome.html)
(the checklist behind many of these choices)

---

## 4. How it was set up, step by step

This is the order things were done for this project. You can repeat it in a fresh AWS account.

### Step 0: tools and an AWS identity

1. Installed the tools: AWS CLI, Terraform, kubectl, Helm, Docker (Colima on the Mac), `gh` (GitHub CLI).
2. Signed in to AWS and created an IAM user, **`minibricks-admin`**, for day-to-day work. Its access key
   is stored only in the `minibricks` profile of `~/.aws/credentials`. The account's root user is not
   used for work.
3. Every AWS command uses that profile: `export AWS_PROFILE=minibricks`.

> Why not root? The root user can do anything, including closing the account, and cannot be limited.
> Day-to-day work should use an IAM identity. See
> [IAM best practices](https://docs.aws.amazon.com/IAM/latest/UserGuide/best-practices.html).

### Step 1: the bootstrap stack (once per AWS account)

`infra/terraform/bootstrap` creates the things every environment shares:

| What | Why |
|---|---|
| S3 bucket for Terraform state | Terraform must remember what it created. The state lives in S3, versioned and encrypted, with S3's built-in locking so two people cannot apply at once. |
| GitHub OIDC provider + 3 IAM roles (`release`, `plan`, `apply`) | GitHub Actions can act in AWS **without any stored password or key**: GitHub proves who it is, AWS hands out short-lived credentials. |
| ECR repositories | Where images are pushed. |
| Argo CD deploy key | A read-only SSH key for the private GitHub repo, added to GitHub and stored in SSM. |

```bash
cd infra/terraform/bootstrap
export GITHUB_TOKEN=$(gh auth token)
terraform init && terraform apply
terraform output          # values the next steps need
```

**Read more:** [Terraform S3 backend](https://developer.hashicorp.com/terraform/language/backend/s3) ·
[GitHub Actions OIDC with AWS](https://docs.github.com/en/actions/security-for-github-actions/security-hardening-your-deployments/configuring-openid-connect-in-amazon-web-services)

### Step 2: build and push the images

The cluster pulls images from ECR, so they must be there first:

```bash
make push REGISTRY=$(terraform -chdir=infra/terraform/bootstrap output -raw image_registry) TAG=<tag>
```

`make push` builds every image for `linux/amd64` (the CPU type of the worker nodes) and pushes it.
The tag is the first 12 characters of the Git commit, so every image traces back to the exact code.

### Step 3: the dev environment (`infra/terraform/envs/dev`)

One `terraform apply` builds the whole environment in about 20 minutes. Terraform works out the order
from the dependencies between modules:

```
network  ──▶  eks  ──▶  data (RDS, S3)  ──▶  platform
(VPC, NAT)    (cluster,   (needs the          (load balancer, IAM roles for pods,
              nodes,       cluster's           AWS Load Balancer Controller,
              add-ons)     security groups)    Argo CD, and the root Argo CD app)
```

```bash
cd infra/terraform/envs/dev
cp terraform.tfvars.example terraform.tfvars    # fill in from the bootstrap outputs
terraform init -backend-config="bucket=$(terraform -chdir=../../bootstrap output -raw state_bucket)"
terraform apply
aws eks update-kubeconfig --name minibricks-dev --region us-east-1
terraform output public_url
```

The choices made in `terraform.tfvars` for this project:

- **Spot nodes** (`node_capacity_type = "SPOT"`) to cut cost to about a third.
- **Seven instance types** (`t3.large`, `t3a.large`, `m6a.large`, `m6i.large`, `m5a.large`, `m5.large`,
  `m7i-flex.large`), all 2 vCPU / 8 GiB. If one type has no Spot capacity, AWS uses another.
- **One NAT gateway** instead of three, to save about $65 a month on dev.

**Read more:** [Terraform: get started on AWS](https://developer.hashicorp.com/terraform/tutorials/aws-get-started) ·
[Terraform: provision an EKS cluster](https://developer.hashicorp.com/terraform/tutorials/kubernetes/eks) (tutorial, very close to what was done here) ·
[Terraform modules](https://developer.hashicorp.com/terraform/language/modules) ·
the community modules used: [terraform-aws-modules/eks](https://registry.terraform.io/modules/terraform-aws-modules/eks/aws/latest) and
[terraform-aws-modules/vpc](https://registry.terraform.io/modules/terraform-aws-modules/vpc/aws/latest)

### Step 4: Argo CD takes over

The last thing Terraform installs is Argo CD and one "root" Argo CD Application. From then on, Terraform
steps back and Argo CD deploys everything else **from Git**, in waves:

| Wave | Argo CD Application | What it installs |
|---|---|---|
| 0 | `traefik` | The router behind the load balancer |
| 1 | `argo-rollouts`, `monitoring` | Canary controller; Prometheus, Grafana, Loki |
| 2 | `minibricks` | The platform itself (Helm chart `deploy/helm/minibricks` with `deploy/values/dev/values.yaml`) |

This pattern is called **app of apps**: one Application whose only job is to create the others.

### Step 5: first sign-up

The first account to sign up on a new platform becomes the organization admin (the only role that can
open Grafana). On dev that is the account `admin`.

---

## 5. EKS: what it is and how to use it

### What AWS manages and what we manage

| AWS manages (control plane) | We manage (data plane) |
|---|---|
| The Kubernetes API server, scheduler, etcd database | The worker nodes (a managed node group: AWS creates and patches the EC2 instances, we choose type and count) |
| High availability of the control plane across AZs | What runs on the nodes (our pods) |
| Kubernetes version upgrades when we ask | Add-ons we choose (below) |

The control plane costs about $0.10 an hour whatever the cluster's size.

### Add-ons installed by Terraform

| Add-on | Why MiniBricks needs it |
|---|---|
| `vpc-cni` | Gives every pod an IP address from the VPC. Also **enforces NetworkPolicies**, which isolate project namespaces from each other (switched on with `enableNetworkPolicy`). |
| `coredns` | DNS inside the cluster (`minibricks-api.minibricks.svc` and so on). |
| `kube-proxy` | Routes traffic to Services. |
| `eks-pod-identity-agent` | Lets pods take on IAM roles (see [Security](#8-security-practices)). |
| `aws-ebs-csi-driver` | Creates EBS disks for pods that need storage. |
| `metrics-server` | Measures pod CPU and memory. **The HPA needs this to autoscale.** |

### Connect to the cluster

```bash
export AWS_PROFILE=minibricks
aws eks update-kubeconfig --name minibricks-dev --region us-east-1   # writes ~/.kube/config
kubectl get nodes                                                     # 3 nodes, Ready
```

Who may connect is decided by **EKS access entries** in Terraform (`cluster_admin_arns`,
`cluster_viewer_arns`), not by whoever created the cluster. To give a teammate access, add their IAM ARN
to that list and apply.

### Everyday commands

```bash
# What is running, and where
kubectl get nodes -L node.kubernetes.io/instance-type,eks.amazonaws.com/capacityType,topology.kubernetes.io/zone
kubectl get pods -A                                  # every pod in every namespace
kubectl get pods -n minibricks                       # the platform
kubectl get pods -n proj-ccc                         # one project's jobs, notebooks, endpoints

# Health and resources
kubectl top nodes                                    # CPU and memory per node (from metrics-server)
kubectl top pods -n minibricks
kubectl get hpa -n minibricks                        # the API autoscaler
kubectl -n argocd get applications                   # Argo CD: everything Synced and Healthy?

# Investigating one pod
kubectl -n minibricks logs deploy/minibricks-ui      # logs
kubectl -n proj-ccc describe pod <pod>               # events: why it is Pending, OOMKilled, ...
kubectl get events -A --sort-by=.lastTimestamp | tail -20
```

To look around Argo CD's own web UI:

```bash
kubectl -n argocd port-forward svc/argocd-server 8081:443     # then open https://localhost:8081
kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d; echo
# user: admin
```

> Look, but don't fix things by hand in the cluster. Argo CD will undo manual changes to anything it
> manages (self-heal). Change Git instead.

### How MiniBricks itself uses EKS

This is where the project goes beyond "an app on Kubernetes": **MiniBricks creates Kubernetes objects
for its users.**

| A user does this in MiniBricks | The API creates this in EKS |
|---|---|
| Creates a project, and starts its first workload | Namespace `proj-<name>` with a ResourceQuota, a LimitRange and a deny-by-default NetworkPolicy |
| Runs a training job | A Kubernetes **Job** (one pod) using the chosen environment image |
| Starts a notebook | A pod running JupyterLab with an EBS disk for the workspace |
| Deploys a model | A **Deployment** + **Service** running the model server, with the chosen number of replicas |
| Adds an alert rule | A `PrometheusRule` and `AlertmanagerConfig` in the project's namespace |
| Picks a size (small / medium / large) | CPU and memory requests and limits on the pod |

So the cluster is shared, but each project is fenced in: its own namespace, its own resource budget, no
network access to other projects, and S3 access limited to its own folder.

**Read more:** [What is Amazon EKS](https://docs.aws.amazon.com/eks/latest/userguide/what-is-eks.html) ·
[Managed node groups](https://docs.aws.amazon.com/eks/latest/userguide/managed-node-groups.html) ·
[EKS add-ons](https://docs.aws.amazon.com/eks/latest/userguide/eks-add-ons.html) ·
[Connect kubectl to EKS](https://docs.aws.amazon.com/eks/latest/userguide/create-kubeconfig.html) ·
[Access entries](https://docs.aws.amazon.com/eks/latest/userguide/access-entries.html) ·
[EKS Best Practices Guide](https://docs.aws.amazon.com/eks/latest/best-practices/introduction.html) ·
[EKS Workshop](https://www.eksworkshop.com/) (free, hands-on, highly recommended) ·
[Kubernetes basics tutorial](https://kubernetes.io/docs/tutorials/kubernetes-basics/) ·
[kubectl quick reference](https://kubernetes.io/docs/reference/kubectl/quick-reference/)

---

## 6. Elasticity: how MiniBricks scales

"Elasticity" means the system adapts its capacity to the load. In Kubernetes on AWS, that happens on
**two levels**, and it helps to keep them apart:

```
Level 1: PODS   (how many copies of each app)      ← decided by Kubernetes (HPA)
Level 2: NODES  (how many EC2 machines)             ← decided by an autoscaler, or by you
```

Pods need room on nodes. If the HPA asks for more pods than the nodes can hold, the extra pods wait in
`Pending` until a node is added.

### 6.1 Pod level: the Horizontal Pod Autoscaler on the API

The API is the part whose load changes most (every page, CLI command and agent heartbeat calls it), so
it scales automatically.

| Setting | Value on dev | Where |
|---|---|---|
| Minimum replicas | 2 (never fewer, so one can fail or be replaced without downtime) | `deploy/values/dev/values.yaml` |
| Maximum replicas | 3 on dev (the chart default is 4) | same |
| Target | 70% average CPU, measured against each pod's CPU **request** (100m) | `deploy/helm/minibricks/values.yaml` |
| Scales | the API Rollout `minibricks-api` | `templates/api/autoscaling.yaml` |

**How the HPA decides**, roughly every 15 seconds:

```
desired replicas = ceil( current replicas × current CPU% ÷ target CPU% )

Example: 2 pods at 140% of their request  →  ceil(2 × 140 ÷ 70) = 4  →  capped at max 3
         3 pods at 20%                    →  ceil(3 × 20 ÷ 70)  = 1  →  kept at min 2
```

It scales up quickly and waits about 5 minutes before scaling down, so a short dip does not remove pods
that will be needed again a moment later.

See it live:

```bash
kubectl -n minibricks get hpa minibricks-api        # TARGETS shows e.g. "cpu: 11%/70%"
kubectl -n minibricks get hpa minibricks-api -w     # watch it change (Ctrl+C to stop)
kubectl -n minibricks describe hpa minibricks-api   # its recent scaling decisions
```

> **Why CPU requests matter.** The HPA's percentage is relative to the pod's *request*, not the node's
> CPU. Every pod in MiniBricks has requests set, for this reason and so that Kubernetes can place pods
> sensibly.

### 6.2 Fixed replica counts (not autoscaled)

| Component | Replicas | Why fixed |
|---|---|---|
| UI | 2 | Serves static files; very light. Two for availability. |
| Traefik (router) | 2 | Two for availability; light. |
| MLflow | 1 | Light use in a school project; one is enough. |
| Model endpoints | Chosen per endpoint by the user | Set in the deploy form. |
| Prometheus, Grafana, Loki | 1 each | Monitoring on dev; they keep data on disks. |

### 6.3 Node level: the managed node group

| Setting | Value | Meaning |
|---|---|---|
| `desired_size` | 3 | How many nodes run now |
| `min_size` | 3 | Never fewer |
| `max_size` | 5 | Never more (leaves room for 2 extra) |
| Placement | One node per AZ | Losing a data centre loses a third of the capacity, not all of it |
| Capacity | Spot, 7 instance types | Cheaper; AWS chooses types that have spare capacity |
| Updates | `max_unavailable = 1` | During node upgrades, replace one node at a time |

**Spot and interruptions.** AWS can reclaim a Spot node with two minutes' notice. EKS managed node
groups handle this: they watch for the warning (and for AWS's earlier "rebalance" hint), start a
replacement node, and drain the old one, moving its pods elsewhere. That is why the platform keeps at
least 2 replicas of everything that serves users, and why **Pod Disruption Budgets** exist:

| Pod Disruption Budget | Rule |
|---|---|
| `minibricks-api` | At least 1 API pod stays up during a drain |
| `traefik` | At least 1 router pod stays up |
| `coredns`, `ebs-csi-controller`, `metrics-server` (from AWS) | At most 1 down at a time |

> **Important: nodes do not scale automatically yet.** There is no Cluster Autoscaler or Karpenter
> installed, so the node group stays at 3 nodes. `max_size = 5` is headroom, not automation. Today, if
> the projects ask for more CPU than 3 nodes have, new pods stay `Pending` until someone adds a node.
> The three nodes currently have plenty of room (requests use well under half their CPU and memory).

**To add nodes by hand**, change `node_count` in `infra/terraform/envs/dev/terraform.tfvars` and run
`terraform apply` (min and desired follow it; max is `node_count + 2`).

**To make it automatic**, the next step would be one of:

| Option | How it works | Fit for MiniBricks |
|---|---|---|
| **Cluster Autoscaler** | Watches for `Pending` pods and raises the node group's desired size (within min/max); removes nodes that stay mostly empty | Simple, works with the existing node group; needs an IAM role and a Helm chart |
| **Karpenter** | Watches for `Pending` pods and launches EC2 instances directly, choosing the cheapest type that fits; consolidates under-used nodes | Faster and cheaper with Spot; a bigger change (replaces the node group) |

### 6.4 Guard rails: quotas and limits per project

Elasticity also needs limits, so one project cannot use the whole cluster.

| Guard | Value | Effect |
|---|---|---|
| **ResourceQuota** per project | 8 CPU, 24 GiB memory (requested), 30 pods | A project cannot request more than this in total. Kubernetes will not start a pod that would go over, so the job waits or fails until room is freed. |
| **LimitRange** per project | Default request 250m CPU / 512 MiB; default limit 1 CPU / 2 GiB; max per container 4 CPU / 8 GiB | Pods without sizes get sensible ones; no single pod can be enormous |
| **Compute sizes** | small: 1 CPU / 2 GiB · medium: 2 CPU / 4 GiB · large: 4 CPU / 8 GiB (limits) | What users pick for jobs, notebooks and endpoints |

Settings live in `api/app/config.py` (`project_quota_*`, `SIZES`) and are applied by
`api/app/backends/kubernetes.py`.

### 6.5 Changing versions without downtime

Scaling is about load; releases are about change. Both must not interrupt users:

| What | Strategy |
|---|---|
| API | **Canary** with Argo Rollouts: 1 new pod (about a third of traffic) for 4 minutes, then 2 for 2 minutes, then all. Prometheus checks error rate, p95 latency and restarts every minute; a failure rolls back automatically. Details in [DEVOPS_GUIDE.md](DEVOPS_GUIDE.md#canary-releases-of-the-api). |
| UI, MLflow | **Rolling update**: start a new pod, wait until it is ready, then stop an old one. |
| Model endpoints | Rolling update with `maxUnavailable: 0`, `maxSurge: 1` (a new pod is ready before an old one leaves); one-click rollback to the previous model version. |

### 6.6 Try it yourself

A small, safe experiment that shows the HPA at work. It starts one temporary pod that calls the API in a
loop for 5 minutes, then deletes itself:

```bash
# terminal 1: watch the autoscaler
kubectl -n minibricks get hpa minibricks-api -w

# terminal 2: generate load from inside the cluster
kubectl -n minibricks run load --rm -i --restart=Never --image=busybox:1.37 -- \
  sh -c 'end=$(($(date +%s)+300)); while [ $(date +%s) -lt $end ]; do
           wget -q -O /dev/null http://minibricks-api:8000/api/openapi.json; done'
```

If CPU passes 70%, the replicas go from 2 to 3. About 5 minutes after the load stops, they go back to 2.
(One busybox loop may not be enough to pass 70%; run the second command in two or three terminals if
nothing happens.)

**Read more:**
[EKS autoscaling overview](https://docs.aws.amazon.com/eks/latest/userguide/autoscaling.html) ·
[HPA concepts](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale/) and
[HPA walkthrough](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale-walkthrough/) (tutorial) ·
[metrics-server on EKS](https://docs.aws.amazon.com/eks/latest/userguide/metrics-server.html) ·
[Requests and limits](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/) ·
[ResourceQuota](https://kubernetes.io/docs/concepts/policy/resource-quotas/) ·
[LimitRange](https://kubernetes.io/docs/concepts/policy/limit-range/) ·
[Pod Disruption Budgets](https://kubernetes.io/docs/tasks/run-application/configure-pdb/) ·
[Rolling updates](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/#rolling-update-deployment) ·
[Using Spot instances](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/using-spot-instances.html) and
[Spot best practices](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/spot-best-practices.html) ·
[Cluster Autoscaler on EKS](https://docs.aws.amazon.com/eks/latest/best-practices/cas.html) ·
[Karpenter on EKS](https://docs.aws.amazon.com/eks/latest/best-practices/karpenter.html)

---

## 7. How a change reaches the cluster: CI/CD and GitOps

```
 you push a commit
        │
        ▼
 GitHub Actions: ci.yml ── lint and test only what changed (API, UI, agent, CLI, images,
        │                   Helm charts, Terraform), build images without pushing, scan
        ▼
 new images in ECR ── release.yml (automatic, once switched on) or `make push` (by hand today)
        │
        ▼
 Git: deploy/values/dev/values.yaml  image.tag: <new tag>   ← the only thing that changes
        │
        ▼
 Argo CD notices the commit (polls Git about every 3 minutes)
        │
        ▼
 EKS: API rolls out as a canary; UI and MLflow as rolling updates
```

**Key idea: CI never talks to the cluster.** It only builds images and edits Git. Argo CD, inside the
cluster, pulls the change. That means no cluster credentials are stored in GitHub, Git always shows what
is deployed, and **rolling back is a `git revert`** of the tag commit.

| Workflow | Runs when | Does |
|---|---|---|
| `ci.yml` | Every push and pull request | Lint, tests, `helm template`, `terraform validate`/tflint, image builds, security scan |
| `release.yml` | Push to `main` (switched off until repository variables are set) | Build and push images to ECR, then commit the new tag to the dev values file |
| `terraform.yml` | Pull requests: `plan` (comment on the PR). Merge: `apply` (from a protected GitHub environment) | Infrastructure changes through review |
| `e2e.yml` | By hand | The end-to-end test suite against a running MiniBricks |

**Deploying today (by hand)**, while `release.yml` is switched off:

```bash
make push REGISTRY=<account>.dkr.ecr.us-east-1.amazonaws.com/minibricks TAG=$(git rev-parse --short=12 HEAD)
# edit deploy/values/dev/values.yaml: image.tag: <that tag>, then commit and push
kubectl -n argocd get applications          # minibricks: Synced / Healthy when done
kubectl -n minibricks get rollout minibricks-api -w
```

**Read more:**
[GitOps principles (OpenGitOps)](https://opengitops.dev/) · [GitOps explained](https://www.gitops.tech/) ·
[Argo CD getting started](https://argo-cd.readthedocs.io/en/stable/getting_started/) ·
[Argo CD core concepts](https://argo-cd.readthedocs.io/en/stable/core_concepts/) ·
[App of apps](https://argo-cd.readthedocs.io/en/stable/operator-manual/cluster-bootstrapping/) ·
[Sync waves](https://argo-cd.readthedocs.io/en/stable/user-guide/sync-waves/) ·
[Automated sync and self-heal](https://argo-cd.readthedocs.io/en/stable/user-guide/auto_sync/) ·
[Argo Rollouts](https://argoproj.github.io/argo-rollouts/), its
[canary strategy](https://argoproj.github.io/argo-rollouts/features/canary/) and
[analysis](https://argoproj.github.io/argo-rollouts/features/analysis/) ·
[Helm quickstart](https://helm.sh/docs/intro/quickstart/) and
[chart template guide](https://helm.sh/docs/chart_template_guide/getting_started/) ·
[Traefik IngressRoute](https://doc.traefik.io/traefik/routing/providers/kubernetes-crd/) ·
[GitHub Actions quickstart](https://docs.github.com/en/actions/get-started/quickstart)

---

## 8. Security practices

| Practice | How it is done here |
|---|---|
| **No root for daily work** | IAM user `minibricks-admin`, profile `minibricks` |
| **No long-lived keys in CI** | GitHub Actions uses OIDC to get short-lived AWS credentials; `plan` is read-only, `apply` runs only from a protected environment |
| **No AWS keys in pods** | **EKS Pod Identity**: each service account (API, MLflow, image builder, runners) is linked to its own small IAM role. Nodes themselves grant pods nothing. |
| **Per-project S3 access** | Runners share one role, but a session tag limits each to `s3://<data bucket>/<its namespace>/*` |
| **Private by default** | Nodes and database sit in private subnets. Only the load balancer is public. |
| **Project isolation** | Namespace per project + NetworkPolicy: deny by default; no access to other projects, private IP ranges or the EC2 metadata service |
| **Encryption** | Kubernetes Secrets (KMS), EBS disks, S3 buckets and RDS are encrypted |
| **Read-only Git access** | Argo CD uses a read-only deploy key kept in SSM |
| **App secrets** | Project secrets are encrypted in the database and masked in job logs |

Not done yet: HTTPS (the site is plain HTTP; it needs a domain and a certificate).

**Read more:** [EKS Pod Identity](https://docs.aws.amazon.com/eks/latest/userguide/pod-identities.html) ·
[Network policies on EKS](https://docs.aws.amazon.com/eks/latest/userguide/cni-network-policy.html) ·
[Kubernetes NetworkPolicy](https://kubernetes.io/docs/concepts/services-networking/network-policies/) ·
[EBS CSI driver](https://docs.aws.amazon.com/eks/latest/userguide/ebs-csi.html) ·
[AWS Load Balancer Controller](https://kubernetes-sigs.github.io/aws-load-balancer-controller/latest/)

---

## 9. Monitoring

Installed by Argo CD from the `monitoring/` chart:

| Tool | Job |
|---|---|
| **Prometheus** | Collects numbers every few seconds: node and pod CPU/memory, API requests and latency, endpoint traffic, job counts |
| **Grafana** | Dashboards, at `<public URL>/grafana/` (organization admins only) |
| **Loki + Alloy** | Collects and searches logs from every pod |
| **Alertmanager** | Sends alerts: API down, many 5xx errors, node not ready, disk almost full, canary aborted, and each project's own rules |

Inside MiniBricks, each project also has a **Monitoring** page (endpoint metrics, drift reports, logs,
alert rules) that reads from the same Prometheus and Loki, limited to that project.

More in [DEVOPS_GUIDE.md §9](DEVOPS_GUIDE.md#9-monitoring).
**Read more:** [kube-prometheus-stack](https://github.com/prometheus-community/helm-charts/tree/main/charts/kube-prometheus-stack) ·
[Prometheus overview](https://prometheus.io/docs/introduction/overview/) ·
[Loki](https://grafana.com/docs/loki/latest/) · [Alloy](https://grafana.com/docs/alloy/latest/)

---

## 10. Cost and teardown

Roughly **$8 a day** for dev with Spot nodes, made of: EKS control plane (~$2.40), NAT gateway, load
balancer, RDS, public IPs, EBS disks and the 3 Spot nodes. The bootstrap stack costs cents a month.

| To save money | How |
|---|---|
| Stop everything when not working | Delete project namespaces first (they own disks and endpoints), then `terraform destroy` in `envs/dev`. Rebuild later with `terraform apply` (~20 min). |
| Avoid surprises | Set an AWS Budget alert on the account. |
| Before a demo | Consider `node_capacity_type = "ON_DEMAND"` for a few hours, so no node is reclaimed mid-demo. |

**Read more:** [AWS Budgets](https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-managing-costs.html)

---

## 11. What is not done yet

Honest list of the gaps, in rough order of usefulness:

1. **Node autoscaling** (Cluster Autoscaler or Karpenter): see [6.3](#63-node-level-the-managed-node-group).
2. **HTTPS** with a domain and an ACM certificate on the load balancer.
3. **Automatic releases**: `release.yml` and `terraform.yml` are written but wait for the GitHub
   repository variables (role ARNs, state bucket).
4. **Production environment**: `envs/prod` and `deploy/values/prod` exist but are not deployed (cost).
   Prod would use on-demand nodes, a NAT gateway per AZ and a Multi-AZ database.
5. **Autoscaling model endpoints** (an HPA per endpoint) and canary releases for endpoints.

---

## 12. A learning path

If you want to understand this setup from scratch, this order works well:

1. **Containers and Kubernetes:** [Kubernetes basics tutorial](https://kubernetes.io/docs/tutorials/kubernetes-basics/), then keep the
   [kubectl quick reference](https://kubernetes.io/docs/reference/kubectl/quick-reference/) open.
2. **AWS foundations:** [What is Amazon EKS](https://docs.aws.amazon.com/eks/latest/userguide/what-is-eks.html) and
   the [VPC NAT gateway page](https://docs.aws.amazon.com/vpc/latest/userguide/vpc-nat-gateway.html) (public vs private subnets).
3. **Infrastructure as code:** [Terraform get started on AWS](https://developer.hashicorp.com/terraform/tutorials/aws-get-started), then
   [Provision an EKS cluster](https://developer.hashicorp.com/terraform/tutorials/kubernetes/eks). Compare it with `infra/terraform/modules/eks`.
4. **Hands-on EKS:** [EKS Workshop](https://www.eksworkshop.com/): the "Fundamentals" and "Autoscaling" chapters match sections 5 and 6 here.
5. **Packaging:** [Helm quickstart](https://helm.sh/docs/intro/quickstart/), then read `deploy/helm/minibricks/templates/api/`.
6. **GitOps:** [Argo CD getting started](https://argo-cd.readthedocs.io/en/stable/getting_started/) and
   [app of apps](https://argo-cd.readthedocs.io/en/stable/operator-manual/cluster-bootstrapping/); then read `deploy/argocd/`.
7. **Autoscaling:** [HPA walkthrough](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale-walkthrough/), then try [6.6](#66-try-it-yourself).
8. **Progressive delivery:** [Argo Rollouts canary](https://argoproj.github.io/argo-rollouts/features/canary/), then the canary section of [DEVOPS_GUIDE.md](DEVOPS_GUIDE.md#canary-releases-of-the-api).
9. **Best practices to grow into:** [EKS Best Practices Guide](https://docs.aws.amazon.com/eks/latest/best-practices/introduction.html).

---

## 13. Where each thing lives in the code

| Topic | Files |
|---|---|
| Account-wide setup (state, CI roles, ECR, deploy key) | `infra/terraform/bootstrap/` |
| Dev environment, its settings | `infra/terraform/envs/dev/main.tf`, `terraform.tfvars` |
| Network | `infra/terraform/modules/network/` |
| EKS cluster, node group, add-ons | `infra/terraform/modules/eks/main.tf` |
| Database and buckets | `infra/terraform/modules/data/` |
| Load balancer, IAM for pods, Argo CD | `infra/terraform/modules/platform/` |
| BYO EC2 machines (created by MiniBricks at run time) | `infra/terraform/modules/compute-node/` |
| Argo CD applications (app of apps) | `deploy/argocd/` |
| Helm chart of the platform | `deploy/helm/minibricks/` |
| API autoscaling, PDB, canary | `deploy/helm/minibricks/templates/api/`, `values.yaml` (`api.autoscaling`, `api.canary`) |
| Per-environment values (image tag, replicas) | `deploy/values/dev/values.yaml`, `deploy/values/prod/values.yaml` |
| Monitoring chart, dashboards, alerts | `monitoring/` |
| What the API creates in Kubernetes for projects | `api/app/backends/kubernetes.py` |
| Project quotas and compute sizes | `api/app/config.py` |
| CI/CD | `.github/workflows/` |
| Operator commands and troubleshooting | [DEVOPS_GUIDE.md](DEVOPS_GUIDE.md) |
