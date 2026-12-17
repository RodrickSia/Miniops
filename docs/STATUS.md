# Requirements status

Where each functional requirement in [SPEC.md](SPEC.md) stands, and how it was checked. Updated 2026-12-17,
on dev image tag `d46cadb3522d`.

## How things were checked

| Check | Result |
|---|---|
| API unit and integration tests (`make test-api`) | 90 passed |
| Image script tests: serving wrapper, `mb-run`, drift job (`make test-images`) | 28 passed |
| Agent and CLI tests | 4 and 4 passed |
| End-to-end suite on **AWS dev** (`make test-e2e URL=<dev>`) | 16 passed in 4.5 minutes |
| Earlier full flow on the local kind cluster | passed (training through rollback, lineage, isolation) |

The end-to-end suite runs against the real deployment: real pods, MLflow, S3, Prometheus, Loki and the
drift image. It uses its own throwaway users and deletes its project at the end.

## By requirement

| Requirement | Status | Checked by |
|---|---|---|
| FR-1.1 Sign-up, sign-in, sessions | Done | e2e on dev |
| FR-1.2 Projects, admin and member roles | Done | e2e on dev: another user gets 404, a member cannot change settings |
| FR-1.3 Personal API tokens | Done | e2e on dev: create, use, revoke |
| FR-2.0 Serverless runners and sizes | Done | e2e on dev: jobs, a notebook, an endpoint and a drift job run as pods |
| FR-2.1 Self-hosted machine (agent) | Done | Integration tests and local runs; not run against dev |
| FR-2.2 / 2.3 / 2.5 BYO EC2 machine through Terraform | Built | Integration tests only. On AWS it needs an IAM role in the target account and starts a real EC2 instance |
| FR-2.4 Role labels | Done | Integration tests |
| FR-3.1 Base environments | Done | e2e on dev |
| FR-3.2 Custom environments (Kaniko) | Built | Local runs; not run on dev |
| FR-3.3 Image digest recorded per run | Done | Integration tests; reruns now take the environment's current image |
| FR-4.1 JupyterLab through the authenticated proxy | Done | e2e on dev starts and stops a server; running cells is covered by integration tests and local runs |
| FR-4.2 / 4.3 Persistent workspace, injected MLflow and S3 settings | Done | Integration tests and local runs |
| FR-4.4 Idle notebooks culled | Built | Integration tests; not timed on dev |
| FR-5.1 / 5.2 Jobs: source, parameters, secrets, lifecycle, cancel, logs | Done | e2e on dev: success, failure with exit code, cancel, rerun, secret not printed |
| FR-5.3 Job linked to an MLflow run and a dataset version | Done | e2e on dev |
| FR-6.1 / 6.2 Hosted MLflow per project, run comparison | Done | e2e on dev (MLflow run with metrics and dataset tag) |
| FR-6.3 / 6.4 Registry, aliases, promotion gate with history | Done | e2e on dev: gate refuses, then passes |
| FR-7.1 / 7.2 / 7.3 DVC on S3, versions, lineage, upload | Done | e2e on dev: identical upload is not a new version, DVC file, lineage |
| FR-8.1 / 8.2 Endpoints with API keys and probes | Done | e2e on dev: no key and wrong key get 401 |
| FR-8.3 Rolling update and rollback | Done | e2e on dev: v1 → v2 → rollback to v1 |
| FR-8.4 RPS, latency and error metrics in Prometheus | Done | e2e on dev |
| FR-9.1 Project monitoring page | Done | UI deployed to dev; its API is covered by e2e |
| FR-9.2 Inference logging (Parquet, PII hashing) | Done | e2e on dev; hashing in the image tests |
| FR-9.3 Drift detection (Evidently, scheduled) | Done | e2e on dev: shifted features are flagged and the HTML report opens |
| FR-9.4 Alert rules (latency, errors, drift, job failure, machine offline) | Done | e2e on dev writes rules without sync errors; delivery to Slack or email not tried |
| FR-9.5 Project-scoped log search | Done | e2e on dev: finds the job's lines, another user gets 404, LogQL injection is refused |
| FR-10.1 Prometheus scrapes nodes, platform and serving pods | Done | Targets up on dev. The EKS control plane and etcd are managed by AWS and not scraped |
| FR-10.2 Grafana dashboards | Done | Platform and project dashboards; Grafana at `/grafana` for org admins only (signed out and forged headers get 401) |
| FR-10.3 Logs for everything | Done | Loki with Alloy (Promtail is end-of-life; see SPEC D15a) |
| FR-10.4 Operator alerts | Done | API down, 5xx, no scheduler leader, queue backlog, node NotReady, disk > 85%, machine offline, API replicas |
| FR-10.5 OpenTelemetry tracing (stretch) | Done; no cost dashboard | Traefik traces every request it routes (UI, API, MLflow, Grafana, endpoints) and passes the trace on; the API (with its SQL, HTTP and AWS calls), MLflow (auto-instrumented), model endpoints (a `model.predict` span) and jobs in the cluster (a span per `mb-run` step) add their spans. Alloy receives OTLP and forwards to Tempo (7 days); Tempo derives a service map and span metrics into Prometheus. Grafana links Loki and Tempo both ways. Jobs on users' own machines are not traced (they cannot reach the collector) |
| FR-11.1 PR checks | Done | Lint, tests, Terraform, Helm (platform and monitoring charts), image builds |
| FR-11.2 Build, push and bump on merge | Built | Switched off until the GitHub repository variables are set; releases are built by hand meanwhile |
| FR-11.3 dev and prod | Done | Separate values files; prod not deployed (cost) |
| FR-11.4 Terraform plan and apply workflow | Built | Needs the same repository variables |
| FR-11.5 Progressive delivery (stretch) | Done for the API | Canary with Argo Rollouts on dev: a release passed all checks, and a release with a failing check was aborted automatically while the old version kept answering |
| FR-12 ML project template | Built | Template and workflow in `templates/ml-project`; not run from a separate repository yet |
| FR-13.1 / 13.2 / 13.3 UI, REST API with OpenAPI, CLI | Done | UI on dev; CLI tests |
| FR-14.1 Encrypted project secrets | Done | e2e on dev: the job sees the secret, the log does not contain it |

## Not done

- Stretch goals (FR-1.4, FR-2.6/2.7, FR-3.4, FR-4.5, FR-5.4–5.6, FR-6.5, FR-7.4, FR-8.5/8.6, FR-9.6–9.8,
  FR-10.5, FR-14.2) are not built, except spot instances (FR-2.6), which dev uses, canary releases of
  the API (FR-11.5) and tracing (FR-10.5; the cost dashboard is not built).
- The UI and MLflow are released as rolling updates, not canaries. Model endpoints have no canary or
  traffic split (FR-8.5).
