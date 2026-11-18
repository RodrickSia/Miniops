import { useMutation, useQuery } from "@tanstack/react-query"
import type { ReactNode } from "react"
import { Link, useNavigate, useParams } from "react-router"
import { toast } from "sonner"
import {
  Cancel01Icon,
  RepeatIcon,
  TestTube01Icon,
} from "@hugeicons/core-free-icons"

import { CodeBlock, Mono } from "@/components/app/copy"
import { Icon } from "@/components/app/icon"
import { LogViewer } from "@/components/app/log-viewer"
import { PageHeader } from "@/components/app/page"
import { computeLabel } from "@/components/app/runs-table"
import { ErrorBlock, LoadingRows } from "@/components/app/states"
import { StatusDot } from "@/components/app/status"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { api, p } from "@/lib/api"
import { duration, formatDate, metric, shortId } from "@/lib/format"
import { useProject } from "@/lib/project"
import { queries } from "@/lib/queries"
import { queryClient } from "@/lib/query"
import type { Run } from "@/lib/types"

const ACTIVE = new Set(["queued", "scheduled", "running"])

export default function RunPage() {
  const { runId = "" } = useParams()
  const { slug } = useProject()
  const navigate = useNavigate()
  const run = useQuery({
    ...queries.run(slug, runId),
    refetchInterval: (query) =>
      query.state.data && ACTIVE.has(query.state.data.status) ? 3000 : false,
  })
  const cancel = useMutation({
    mutationFn: () => api.post<Run>(p(slug, `/runs/${runId}/cancel`)),
    onSuccess: (data) => {
      queryClient.setQueryData(queries.run(slug, runId).queryKey, data)
      toast.success(
        data.status === "cancelled" ? "Run cancelled." : "Stopping the run."
      )
    },
    onError: (error) => toast.error(error.message),
  })
  const rerun = useMutation({
    mutationFn: () => api.post<Run>(p(slug, `/runs/${runId}/rerun`)),
    onSuccess: (data) => navigate(`/p/${slug}/runs/${data.id}`),
    onError: (error) => toast.error(error.message),
  })

  if (run.isPending) {
    return (
      <div className="p-6">
        <LoadingRows rows={6} />
      </div>
    )
  }
  if (run.error) {
    return (
      <div className="p-6">
        <ErrorBlock error={run.error} title="Run not found" />
      </div>
    )
  }
  const r = run.data
  const active = ACTIVE.has(r.status)
  const listPath =
    r.kind === "notebook"
      ? `/p/${slug}/compute`
      : r.kind === "serving"
        ? `/p/${slug}/serving`
        : `/p/${slug}/jobs`
  const listLabel =
    r.kind === "notebook"
      ? "Compute"
      : r.kind === "serving"
        ? "Serving"
        : "Jobs"

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[{ label: listLabel, to: listPath }, { label: r.name }]}
        title={
          <span className="flex items-center gap-3">
            {r.name}
            <Badge variant="outline" className="font-normal capitalize">
              {r.kind}
            </Badge>
          </span>
        }
        actions={
          <>
            {r.mlflow_run_id ? (
              <Button variant="outline" asChild>
                <Link to={`/p/${slug}/experiments?run=${r.mlflow_run_id}`}>
                  <Icon icon={TestTube01Icon} data-icon="inline-start" />
                  MLflow run
                </Link>
              </Button>
            ) : null}
            {r.kind === "job" && !active ? (
              <Button
                variant="outline"
                onClick={() => rerun.mutate()}
                disabled={rerun.isPending}
              >
                <Icon icon={RepeatIcon} data-icon="inline-start" />
                Run again
              </Button>
            ) : null}
            {active ? (
              <Button
                variant="destructive"
                onClick={() => cancel.mutate()}
                disabled={cancel.isPending}
              >
                <Icon icon={Cancel01Icon} data-icon="inline-start" />
                Cancel
              </Button>
            ) : null}
          </>
        }
        meta={
          <>
            <StatusDot status={r.status} />
            <Meta label="Run">
              <Mono>{shortId(r.id)}</Mono>
            </Meta>
            <Meta label="Compute">{computeLabel(r)}</Meta>
            <Meta label="Started">
              {r.started_at ? formatDate(r.started_at) : "Not yet"}
            </Meta>
            <Meta label="Duration">
              {r.started_at ? duration(r.started_at, r.finished_at) : "—"}
            </Meta>
            {r.exit_code !== null ? (
              <Meta label="Exit code">{r.exit_code}</Meta>
            ) : null}
            {r.attempt > 1 ? <Meta label="Attempt">{r.attempt}</Meta> : null}
          </>
        }
      />
      {r.message ? (
        <div
          className={
            r.status === "failed"
              ? "border-b bg-destructive/5 px-6 py-2 text-xs text-destructive"
              : "border-b bg-muted/40 px-6 py-2 text-xs text-muted-foreground"
          }
        >
          {r.message}
        </div>
      ) : null}
      <Tabs defaultValue="logs" className="min-h-0 flex-1 gap-0 px-6 pt-3 pb-5">
        <TabsList>
          <TabsTrigger value="logs">Logs</TabsTrigger>
          <TabsTrigger value="details">Details</TabsTrigger>
          {r.mlflow_run_id ? (
            <TabsTrigger value="metrics">Metrics</TabsTrigger>
          ) : null}
        </TabsList>
        <TabsContent value="logs" className="flex min-h-0 flex-col pt-3">
          <LogViewer slug={slug} run={r} className="min-h-[24rem] flex-1" />
        </TabsContent>
        <TabsContent
          value="details"
          className="scrollbar-thin overflow-y-auto pt-3"
        >
          <RunDetails run={r} slug={slug} />
        </TabsContent>
        {r.mlflow_run_id ? (
          <TabsContent
            value="metrics"
            className="scrollbar-thin overflow-y-auto pt-3"
          >
            <RunMetrics slug={slug} mlflowRunId={r.mlflow_run_id} />
          </TabsContent>
        ) : null}
      </Tabs>
    </div>
  )
}

function Meta({ label, children }: { label: string; children: ReactNode }) {
  return (
    <span className="flex items-center gap-1.5">
      <span className="text-muted-foreground/80">{label}</span>
      <span className="text-foreground">{children}</span>
    </span>
  )
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[11rem_1fr] gap-4 border-b py-2.5 last:border-b-0">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  )
}

function RunDetails({ run, slug }: { run: Run; slug: string }) {
  const spec = run.spec as {
    entrypoint?: string
    params?: Record<string, unknown>
    requirements?: string
    source?: {
      type?: string
      git_url?: string
      git_ref?: string
      bundle_key?: string
    }
    env?: Record<string, string>
    secrets?: string[]
    experiment?: string
    timeout_seconds?: number
    environment?: string
  }
  return (
    <div className="grid gap-6 xl:grid-cols-2">
      <dl className="rounded-lg border bg-card px-4 text-[13px]">
        <Row label="Run ID">
          <Mono>{run.id}</Mono>
        </Row>
        <Row label="Image">
          <span className="font-mono text-xs">{run.image}</span>
          {run.image_digest ? (
            <div className="font-mono text-[11px] text-muted-foreground">
              {run.image_digest}
            </div>
          ) : null}
        </Row>
        {spec.source ? (
          <Row label="Code">
            {spec.source.type === "git" ? (
              <span className="font-mono text-xs">
                {spec.source.git_url} @ {spec.source.git_ref ?? "main"}
              </span>
            ) : (
              <span className="capitalize">
                {spec.source.type === "bundle"
                  ? "Uploaded files"
                  : "Inline script"}
              </span>
            )}
          </Row>
        ) : null}
        {run.git_commit ? (
          <Row label="Git commit">
            <Mono>{run.git_commit}</Mono>
          </Row>
        ) : null}
        {spec.entrypoint ? (
          <Row label="Command">
            <span className="font-mono text-xs">{spec.entrypoint}</span>
          </Row>
        ) : null}
        {run.dataset_version_id ? (
          <Row label="Dataset version">
            <Link
              to={`/p/${slug}/data?version=${run.dataset_version_id}`}
              className="text-primary hover:underline"
            >
              {shortId(run.dataset_version_id)}
            </Link>
          </Row>
        ) : null}
        {spec.experiment ? (
          <Row label="Experiment">{spec.experiment}</Row>
        ) : null}
        {spec.timeout_seconds ? (
          <Row label="Time limit">
            {Math.round(spec.timeout_seconds / 60)} minutes
          </Row>
        ) : null}
        {spec.secrets?.length ? (
          <Row label="Secrets">{spec.secrets.join(", ")}</Row>
        ) : null}
        <Row label="Created">{formatDate(run.created_at)}</Row>
        <Row label="Finished">
          {run.finished_at ? formatDate(run.finished_at) : "—"}
        </Row>
      </dl>
      <div className="flex flex-col gap-4">
        {spec.params && Object.keys(spec.params).length ? (
          <div className="overflow-hidden rounded-lg border bg-card">
            <Table>
              <TableHeader>
                <TableRow className="bg-muted/40 hover:bg-muted/40">
                  <TableHead>Parameter</TableHead>
                  <TableHead>Value</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {Object.entries(spec.params).map(([key, value]) => (
                  <TableRow key={key}>
                    <TableCell className="font-mono text-xs">{key}</TableCell>
                    <TableCell className="font-mono text-xs">
                      {String(value)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        ) : null}
        {spec.requirements ? <CodeBlock code={spec.requirements} /> : null}
      </div>
    </div>
  )
}

function RunMetrics({
  slug,
  mlflowRunId,
}: {
  slug: string
  mlflowRunId: string
}) {
  const run = useQuery(queries.mlflowRun(slug, mlflowRunId))
  if (run.isPending) return <LoadingRows rows={4} />
  if (run.error)
    return <ErrorBlock error={run.error} title="MLflow is not reachable" />
  const metrics = Object.entries(run.data.metrics)
  const params = Object.entries(run.data.params)
  return (
    <div className="grid gap-6 xl:grid-cols-2">
      <KeyValues
        title="Metrics"
        rows={metrics.map(([k, v]) => [k, metric(v)])}
        empty="No metrics were logged."
      />
      <KeyValues
        title="Parameters"
        rows={params}
        empty="No parameters were logged."
      />
      {run.data.models && run.data.models.length ? (
        <div className="flex flex-col gap-2">
          <h3 className="text-sm font-medium">Registered models</h3>
          <div className="flex flex-wrap gap-2">
            {run.data.models.map((m) => (
              <Link
                key={`${m.name}-${m.version}`}
                to={`/p/${slug}/models/${m.name.split(".").pop()}`}
              >
                <Badge variant="secondary">
                  {m.name} v{m.version}
                </Badge>
              </Link>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  )
}

function KeyValues({
  title,
  rows,
  empty,
}: {
  title: string
  rows: [string, string][]
  empty: string
}) {
  return (
    <div className="overflow-hidden rounded-lg border bg-card">
      <Table>
        <TableHeader>
          <TableRow className="bg-muted/40 hover:bg-muted/40">
            <TableHead>{title}</TableHead>
            <TableHead className="text-right">Value</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.length === 0 ? (
            <TableRow>
              <TableCell colSpan={2} className="text-muted-foreground">
                {empty}
              </TableCell>
            </TableRow>
          ) : (
            rows.map(([key, value]) => (
              <TableRow key={key}>
                <TableCell className="font-mono text-xs">{key}</TableCell>
                <TableCell className="text-right font-mono text-xs tabular">
                  {value}
                </TableCell>
              </TableRow>
            ))
          )}
        </TableBody>
      </Table>
    </div>
  )
}
