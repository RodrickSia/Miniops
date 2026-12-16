export type Role = "admin" | "member"

export interface User {
  id: string
  username: string
  display_name: string
  is_org_admin: boolean
  created_at: string
}

export interface Me extends User {
  projects: { slug: string; name: string; role: Role }[]
}

export interface Project {
  id: string
  slug: string
  name: string
  description: string
  created_at: string
  max_concurrent_runs: number
  max_cpu_hours_per_day: number
  aws_role_arn: string | null
  gate_metric: string
  gate_threshold: number
  gate_direction: "max" | "min"
  role: Role
}

export type RunStatus =
  "queued" | "scheduled" | "running" | "succeeded" | "failed" | "cancelled"
export type RunKind = "job" | "notebook" | "serving" | "build" | "terraform"

export interface Run {
  id: string
  kind: RunKind
  name: string
  status: RunStatus
  message: string | null
  compute_type: "serverless" | "machine"
  machine_id: string | null
  claimed_by: string | null
  size: string
  image: string
  image_digest: string | null
  environment_id: string | null
  spec: Record<string, unknown>
  mlflow_run_id: string | null
  git_commit: string | null
  dataset_version_id: string | null
  outputs: Record<string, unknown>
  exit_code: number | null
  attempt: number
  created_by: string | null
  created_at: string
  scheduled_at: string | null
  started_at: string | null
  finished_at: string | null
}

export interface NotebookServer extends Run {
  owner: string | null
  environment: string | null
}

export interface Page<T> {
  items: T[]
  total: number
}

export interface LogLine {
  id: number
  ts: string
  stream: "stdout" | "stderr"
  line: string
}

export interface Machine {
  id: string
  name: string
  type: "self_hosted" | "ec2"
  status:
    | "provisioning"
    | "online"
    | "busy"
    | "offline"
    | "terminating"
    | "terminated"
    | "error"
  labels: string[]
  specs: Record<string, unknown>
  metrics: Record<string, unknown>
  instance_type: string | null
  region: string | null
  address: string | null
  last_heartbeat_at: string | null
  tf_outputs: Record<string, unknown>
  error: string | null
  created_at: string
}

export interface ComputeOverview {
  serverless_enabled: boolean
  sizes: { name: string; cpu: number; memory_mb: number }[]
  quota: { max_concurrent_runs: number; max_cpu_hours_per_day: number }
  usage: { concurrent_runs: number; cpu_hours_today: number }
  machines: Machine[]
  ec2_instance_types: string[]
}

export interface Registration {
  machine: Machine
  registration_token: string | null
  install_command: string | null
  expires_at: string | null
}

export interface Environment {
  id: string
  name: string
  kind: "base" | "custom"
  description: string
  base_environment: string | null
  image: string
  image_digest: string | null
  requirements: string
  conda_yaml: string
  status: "ready" | "building" | "failed"
  build_run_id: string | null
  created_at: string
}

export interface DatasetVersion {
  id: string
  version: number
  filename: string
  md5: string
  size_bytes: number
  s3_uri: string
  schema_info: {
    columns?: { name: string; type: string }[]
    format?: string
    rows_sampled?: number
  }
  message: string
  source_run_id: string | null
  created_by: string | null
  created_at: string
}

export interface Dataset {
  id: string
  name: string
  description: string
  created_at: string
  latest: DatasetVersion | null
  version_count: number
}

export interface DatasetDetail extends Dataset {
  versions: DatasetVersion[]
}

export interface LineageNode {
  id: string
  type: "dataset" | "run" | "model" | "deployment"
  label: string
  status?: string
  [key: string]: unknown
}

export interface Lineage {
  nodes: LineageNode[]
  edges: { source: string; target: string }[]
}

export interface Experiment {
  id: string
  name: string
  path: string
  last_update_time: number | null
  creation_time: number | null
}

export interface MlflowRun {
  run_id: string
  run_name: string
  experiment_id: string
  status: string
  start_time: number | null
  end_time: number | null
  metrics: Record<string, number>
  params: Record<string, string>
  tags: Record<string, string>
  platform_run_id?: string | null
  models?: { name: string; version: string }[]
}

export interface RegisteredModel {
  name: string
  full_name: string
  description: string
  aliases: Record<string, string>
  latest_version: string | null
  last_updated: number | null
}

export interface ModelVersion {
  name: string
  version: string
  run_id: string | null
  source: string
  status: string
  created_at: number | null
  aliases: string[]
  metrics: Record<string, number>
  params: Record<string, string>
  tags: Record<string, string>
}

export interface Promotion {
  id: string
  model_name: string
  version: string
  alias: string
  metric_name: string | null
  metric_value: number | null
  threshold: number | null
  direction: string | null
  passed: boolean
  reason: string
  promoted_by: string | null
  promoted_by_name?: string | null
  created_at: string
}

export interface ModelDetail {
  name: string
  full_name: string
  gate: { metric: string; threshold: number; direction: "max" | "min" }
  versions: ModelVersion[]
  promotions: Promotion[]
  deployments: { name: string; version: string; status: string }[]
}

export interface Deployment {
  id: string
  name: string
  model_name: string
  model_version: string
  status: "pending" | "deploying" | "ready" | "failed" | "stopped"
  message: string | null
  compute_type: "serverless" | "machine"
  machine_id: string | null
  size: string
  replicas: number
  image: string
  current_revision: number
  api_key_prefix: string
  created_at: string
  updated_at: string
  url: string
  machine_address?: string | null
}

export interface DeploymentRevision {
  revision: number
  model_name: string
  model_version: string
  reason: string
  rolled_back_from: number | null
  created_at: string
}

export interface WorkspaceItem {
  id: string
  parent_id: string | null
  type: "folder" | "notebook"
  name: string
  revision: number
  attached_server_id: string | null
  created_by: string | null
  updated_by: string | null
  created_at: string
  updated_at: string
}

export interface NotebookCell {
  id?: string
  cell_type: "code" | "markdown" | "raw"
  source: string | string[]
  metadata: Record<string, unknown>
  outputs?: NotebookOutput[]
  execution_count?: number | null
}

export interface NotebookOutput {
  output_type: "stream" | "execute_result" | "display_data" | "error"
  name?: "stdout" | "stderr"
  text?: string | string[]
  data?: Record<string, unknown>
  metadata?: Record<string, unknown>
  execution_count?: number | null
  ename?: string
  evalue?: string
  traceback?: string[]
}

export interface NotebookContent {
  cells: NotebookCell[]
  metadata: Record<string, unknown>
  nbformat: number
  nbformat_minor: number
}

export interface WorkspaceItemDetail extends WorkspaceItem {
  content: NotebookContent | null
}

export interface ApiToken {
  id: string
  name: string
  prefix: string
  created_at: string
  last_used_at: string | null
  expires_at: string | null
}

export interface Secret {
  name: string
  created_at: string
  updated_at: string
}

export interface Member {
  user: User
  role: Role
}

// --- monitoring (FR-9) --------------------------------------------------------------------------

/** A Prometheus series: its labels and [unix seconds, value] points. */
export interface Series {
  labels: Record<string, string>
  points: [number, number][]
}

export interface InstantValue {
  labels: Record<string, string>
  value: number
}

export interface JobStats {
  hours: number
  total: number
  by_status: Record<string, number>
  failure_rate: number | null
  duration_seconds: { mean: number | null; p95: number | null }
  queue_wait_seconds: { mean: number | null; p95: number | null }
  per_hour: { hour: string; succeeded: number; failed: number; other: number }[]
}

export interface MonitoringMachine {
  id: string
  name: string
  type: string
  status: string
  labels: string[]
  last_heartbeat_at: string | null
  cpu_percent: number | null
  memory_percent: number | null
  disk_percent: number | null
}

export interface MonitoringOverview {
  metrics_enabled: boolean
  logs_enabled: boolean
  metrics_error: string | null
  grafana_path: string | null
  jobs: JobStats
  endpoints: {
    name: string
    model: string
    version: string
    status: string
    logged_rows_24h: number
    drift_share: number | null
    dataset_drift: boolean | null
    drift_checked_at: string | null
  }[]
  machines: MonitoringMachine[]
  alerts: { rules: number; firing: number }
}

export interface MonitoringJobs extends JobStats {
  cpu: Series[]
  memory: Series[]
  quota: Record<string, { used?: number; hard?: number }>
  metrics_error: string | null
}

export interface MonitoringModel {
  name: string
  aliases: Record<string, string>
  versions: {
    version: string
    created_at: string | number | null
    aliases: string[]
    metrics: Record<string, number>
    endpoints: string[]
  }[]
}

export interface EndpointMetrics {
  name: string
  model: string
  version: string
  status: string
  rps: Series[]
  error_rate: Series[]
  p50: Series[]
  p95: Series[]
  p99: Series[]
  prediction_classes: InstantValue[]
  prediction_buckets: InstantValue[]
  metrics_error: string | null
  logged_rows_24h: number
  settings: {
    sample_rate: number
    pii_fields: string[]
    drift_enabled: boolean
  }
}

export interface DriftFeature {
  score: number
  value: number
  drifted: boolean
  method: string
  threshold: number
}

export interface DriftReport {
  id: string
  endpoint: string
  model_version: string
  reference: string
  reference_rows: number
  current_rows: number
  drift_share: number | null
  dataset_drift: boolean | null
  features: Record<string, DriftFeature>
  run_id: string | null
  created_at: string
  has_report: boolean
}

export interface LogsOut {
  lines: {
    ts: number
    line: string
    pod: string | null
    container: string | null
    run_id: string | null
    endpoint: string | null
    kind: string | null
  }[]
  error: string | null
  enabled: boolean
}

export interface AlertRule {
  id: string
  name: string
  kind: string
  endpoint: string | null
  threshold: number
  for_minutes: number
  channel: string
  target_hint: string | null
  enabled: boolean
  sync_error: string | null
  created_at: string
  description: string
}

export interface AlertsOut {
  rules: AlertRule[]
  firing: {
    alert: string | null
    rule: string | null
    endpoint: string | null
    machine: string | null
  }[]
  error?: string | null
}
