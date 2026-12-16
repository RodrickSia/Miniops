import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useMemo, useState, type FormEvent } from "react"
import { Link, useSearchParams } from "react-router"
import { toast } from "sonner"
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  XAxis,
  YAxis,
} from "recharts"
import {
  Activity01Icon,
  AlertDiamondIcon,
  Delete02Icon,
  LinkSquare02Icon,
  Notification03Icon,
  PlayIcon,
  Search01Icon,
} from "@hugeicons/core-free-icons"

import { Icon } from "@/components/app/icon"
import { Meta, PageBody, PageHeader, Section } from "@/components/app/page"
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/app/states"
import { StatusDot } from "@/components/app/status"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  ChartContainer,
  ChartTooltip,
  ChartTooltipContent,
  type ChartConfig,
} from "@/components/ui/chart"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { api, ApiError, p } from "@/lib/api"
import { formatDate, metric, shortId, timeAgo } from "@/lib/format"
import { useProject } from "@/lib/project"
import type {
  AlertRule,
  AlertsOut,
  DriftReport,
  EndpointMetrics,
  LogsOut,
  MonitoringJobs,
  MonitoringModel,
  MonitoringOverview,
  Series,
} from "@/lib/types"

const PALETTE = [
  "var(--chart-1)",
  "var(--chart-2)",
  "var(--chart-3)",
  "var(--chart-4)",
  "var(--chart-5)",
]

const TABS = ["overview", "endpoints", "drift", "logs", "alerts"] as const
type Tab = (typeof TABS)[number]

const mk = {
  all: (slug: string) => ["monitoring", slug] as const,
  overview: (slug: string) => ["monitoring", slug, "overview"] as const,
  jobs: (slug: string) => ["monitoring", slug, "jobs"] as const,
  models: (slug: string) => ["monitoring", slug, "models"] as const,
  endpoint: (slug: string, name: string, minutes: number) =>
    ["monitoring", slug, "endpoint", name, minutes] as const,
  drift: (slug: string, endpoint: string) =>
    ["monitoring", slug, "drift", endpoint] as const,
  alerts: (slug: string) => ["monitoring", slug, "alerts"] as const,
}

const percent = (v: number | null | undefined, digits = 0) =>
  v == null ? "—" : `${(v * 100).toFixed(digits)}%`

/** Run lengths: "42 s", "7 min", "2.5 h". */
const span = (v: number | null | undefined) =>
  v == null
    ? "—"
    : v < 60
      ? `${Math.round(v)} s`
      : v < 3600
        ? `${Math.round(v / 60)} min`
        : `${(v / 3600).toFixed(1)} h`

const seconds = (v: number | null | undefined) =>
  v == null ? "—" : v < 1 ? `${Math.round(v * 1000)} ms` : `${v.toFixed(2)} s`

export default function MonitoringPage() {
  const project = useProject()
  const [params, setParams] = useSearchParams()
  const tab = (TABS as readonly string[]).includes(params.get("tab") ?? "")
    ? (params.get("tab") as Tab)
    : "overview"
  const overview = useQuery({
    queryKey: mk.overview(project.slug),
    queryFn: () =>
      api.get<MonitoringOverview>(p(project.slug, "/monitoring/overview")),
    refetchInterval: 30_000,
  })
  const setTab = (next: string) =>
    setParams(
      (prev) => {
        const out = new URLSearchParams(prev)
        out.set("tab", next)
        return out
      },
      { replace: true }
    )

  return (
    <>
      <PageHeader
        title="Monitoring"
        description="Jobs, endpoints, drift, logs and alerts for this project."
        actions={
          overview.data?.grafana_path ? (
            <Button variant="outline" size="sm" asChild>
              <a
                href={`${overview.data.grafana_path}/d/minibricks-project?var-project=${project.slug}`}
                target="_blank"
                rel="noreferrer"
              >
                <Icon icon={LinkSquare02Icon} data-icon="inline-start" />
                Open in Grafana
              </a>
            </Button>
          ) : null
        }
      />
      <PageBody>
        {overview.data && !overview.data.metrics_enabled ? (
          <Alert>
            <Icon icon={AlertDiamondIcon} />
            <AlertTitle>Metrics are not set up here</AlertTitle>
            <AlertDescription>
              This installation has no Prometheus, so charts stay empty. Job
              statistics, drift reports and alert rules still work.
            </AlertDescription>
          </Alert>
        ) : overview.data?.metrics_error ? (
          <Alert>
            <Icon icon={AlertDiamondIcon} />
            <AlertTitle>Metrics are unavailable right now</AlertTitle>
            <AlertDescription>{overview.data.metrics_error}</AlertDescription>
          </Alert>
        ) : null}
        <Tabs value={tab} onValueChange={setTab}>
          <TabsList>
            <TabsTrigger value="overview">Overview</TabsTrigger>
            <TabsTrigger value="endpoints">Endpoints</TabsTrigger>
            <TabsTrigger value="drift">Drift</TabsTrigger>
            <TabsTrigger value="logs">Logs</TabsTrigger>
            <TabsTrigger value="alerts">
              Alerts
              {overview.data?.alerts.firing ? (
                <Badge variant="destructive">
                  {overview.data.alerts.firing}
                </Badge>
              ) : null}
            </TabsTrigger>
          </TabsList>
          <TabsContent value="overview" className="pt-4">
            {overview.isPending ? (
              <LoadingRows />
            ) : overview.isError ? (
              <ErrorBlock error={overview.error} />
            ) : (
              <OverviewTab data={overview.data} />
            )}
          </TabsContent>
          <TabsContent value="endpoints" className="pt-4">
            <EndpointsTab endpoints={overview.data?.endpoints ?? []} />
          </TabsContent>
          <TabsContent value="drift" className="pt-4">
            <DriftTab endpoints={overview.data?.endpoints ?? []} />
          </TabsContent>
          <TabsContent value="logs" className="pt-4">
            <LogsTab
              endpoints={overview.data?.endpoints ?? []}
              enabled={overview.data?.logs_enabled ?? true}
            />
          </TabsContent>
          <TabsContent value="alerts" className="pt-4">
            <AlertsTab endpoints={overview.data?.endpoints ?? []} />
          </TabsContent>
        </Tabs>
      </PageBody>
    </>
  )
}

// --- charts -----------------------------------------------------------------------------------------

/** Line chart of Prometheus series; one line per series, labelled by `label`. */
function SeriesChart({
  series,
  label,
  format,
  height = "h-48",
}: {
  series: Series[]
  label: (s: Series) => string
  format: (v: number) => string
  height?: string
}) {
  const { rows, keys, config } = useMemo(() => {
    const byTime = new Map<number, Record<string, number>>()
    const keys = series.map((_, i) => `s${i}`)
    series.forEach((s, i) => {
      for (const [t, v] of s.points) {
        const row = byTime.get(t) ?? { t }
        row[`s${i}`] = Number.isFinite(v) ? v : 0
        byTime.set(t, row)
      }
    })
    const config: ChartConfig = {}
    series.forEach((s, i) => {
      config[`s${i}`] = {
        label: label(s),
        color: PALETTE[i % PALETTE.length],
      }
    })
    const rows = [...byTime.values()].sort((a, b) => a.t - b.t)
    return { rows, keys, config }
  }, [series, label])

  if (!rows.length) {
    return (
      <p className="py-10 text-center text-xs text-muted-foreground">
        No data in this window.
      </p>
    )
  }
  return (
    <ChartContainer config={config} className={`aspect-auto ${height} w-full`}>
      <LineChart data={rows} margin={{ left: 4, right: 8, top: 8 }}>
        <CartesianGrid vertical={false} />
        <XAxis
          dataKey="t"
          type="number"
          domain={["dataMin", "dataMax"]}
          tickLine={false}
          axisLine={false}
          tickMargin={8}
          minTickGap={40}
          tickFormatter={(t: number) =>
            new Date(t * 1000).toLocaleTimeString([], {
              hour: "2-digit",
              minute: "2-digit",
            })
          }
        />
        <YAxis
          tickLine={false}
          axisLine={false}
          width={56}
          tickFormatter={format}
        />
        <ChartTooltip
          content={
            <ChartTooltipContent
              labelFormatter={(_, payload) => {
                const t = payload?.[0]?.payload?.t as number | undefined
                return t ? new Date(t * 1000).toLocaleString() : ""
              }}
            />
          }
        />
        {keys.map((k) => (
          <Line
            key={k}
            dataKey={k}
            type="monotone"
            stroke={`var(--color-${k})`}
            strokeWidth={1.75}
            dot={false}
            isAnimationActive={false}
          />
        ))}
      </LineChart>
    </ChartContainer>
  )
}

function Stat({
  label,
  value,
  hint,
}: {
  label: string
  value: string
  hint?: string
}) {
  return (
    <Card size="sm">
      <CardHeader>
        <CardDescription>{label}</CardDescription>
        <CardTitle className="text-2xl tabular-nums">{value}</CardTitle>
        {hint ? <p className="text-xs text-muted-foreground">{hint}</p> : null}
      </CardHeader>
    </Card>
  )
}

// --- overview ---------------------------------------------------------------------------------------

function OverviewTab({ data }: { data: MonitoringOverview }) {
  const project = useProject()
  const jobs = useQuery({
    queryKey: mk.jobs(project.slug),
    queryFn: () => api.get<MonitoringJobs>(p(project.slug, "/monitoring/jobs")),
    refetchInterval: 60_000,
  })
  const models = useQuery({
    queryKey: mk.models(project.slug),
    queryFn: () =>
      api.get<MonitoringModel[]>(p(project.slug, "/monitoring/models")),
  })
  const j = data.jobs
  const perHour = j.per_hour.map((h) => ({
    ...h,
    label: new Date(h.hour).toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
    }),
  }))
  const jobsConfig = {
    succeeded: { label: "Succeeded", color: "var(--chart-2)" },
    failed: { label: "Failed", color: "var(--destructive)" },
    other: { label: "Other", color: "var(--chart-4)" },
  } satisfies ChartConfig

  return (
    <div className="flex flex-col gap-6">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <Stat label={`Jobs (${j.hours} h)`} value={String(j.total)} />
        <Stat label="Failure rate" value={percent(j.failure_rate, 1)} />
        <Stat
          label="Mean duration"
          value={span(j.duration_seconds.mean)}
          hint={`p95 ${span(j.duration_seconds.p95)}`}
        />
        <Stat label="Queue wait p95" value={span(j.queue_wait_seconds.p95)} />
        <Stat
          label="Alerts firing"
          value={String(data.alerts.firing)}
          hint={`${data.alerts.rules} rules`}
        />
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Jobs per hour</CardTitle>
            <CardDescription>By outcome, last {j.hours} hours.</CardDescription>
          </CardHeader>
          <CardContent>
            {perHour.length ? (
              <ChartContainer
                config={jobsConfig}
                className="aspect-auto h-48 w-full"
              >
                <BarChart data={perHour} margin={{ left: 4, right: 8, top: 8 }}>
                  <CartesianGrid vertical={false} />
                  <XAxis
                    dataKey="label"
                    tickLine={false}
                    axisLine={false}
                    tickMargin={8}
                  />
                  <YAxis
                    tickLine={false}
                    axisLine={false}
                    width={32}
                    allowDecimals={false}
                  />
                  <ChartTooltip content={<ChartTooltipContent />} />
                  <Bar
                    dataKey="succeeded"
                    stackId="a"
                    fill="var(--color-succeeded)"
                  />
                  <Bar
                    dataKey="failed"
                    stackId="a"
                    fill="var(--color-failed)"
                  />
                  <Bar
                    dataKey="other"
                    stackId="a"
                    fill="var(--color-other)"
                    radius={[3, 3, 0, 0]}
                  />
                </BarChart>
              </ChartContainer>
            ) : (
              <p className="py-10 text-center text-xs text-muted-foreground">
                No jobs ran in this window.
              </p>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Project CPU</CardTitle>
            <CardDescription>
              Cores used by the project&apos;s pods (jobs, notebooks,
              endpoints).
              {jobs.data?.quota?.["limits.cpu"] ? (
                <>
                  {" "}
                  Quota {metric(jobs.data.quota["limits.cpu"].used)} of{" "}
                  {metric(jobs.data.quota["limits.cpu"].hard)} cores.
                </>
              ) : null}
            </CardDescription>
          </CardHeader>
          <CardContent>
            {jobs.isPending ? (
              <LoadingRows rows={3} />
            ) : (
              <SeriesChart
                series={jobs.data?.cpu ?? []}
                label={(s) => s.labels.pod ?? "pod"}
                format={(v) => v.toFixed(2)}
              />
            )}
          </CardContent>
        </Card>
      </div>

      <Section
        title="Endpoints"
        description="Inference rows logged and the latest drift check, per endpoint."
      >
        {data.endpoints.length ? (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Endpoint</TableHead>
                <TableHead>Model</TableHead>
                <TableHead>Status</TableHead>
                <TableHead className="text-right">Rows logged (24 h)</TableHead>
                <TableHead>Drift</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.endpoints.map((e) => (
                <TableRow key={e.name}>
                  <TableCell className="font-medium">
                    <Link
                      to={`/p/${project.slug}/serving/${e.name}`}
                      className="hover:underline"
                    >
                      {e.name}
                    </Link>
                  </TableCell>
                  <TableCell>
                    {e.model} v{e.version}
                  </TableCell>
                  <TableCell>
                    <StatusDot status={e.status} />
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {e.logged_rows_24h.toLocaleString()}
                  </TableCell>
                  <TableCell>
                    <DriftBadge
                      drifted={e.dataset_drift}
                      share={e.drift_share}
                    />
                    {e.drift_checked_at ? (
                      <span className="ml-2 text-xs text-muted-foreground">
                        {timeAgo(e.drift_checked_at)}
                      </span>
                    ) : null}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        ) : (
          <p className="text-xs text-muted-foreground">
            No endpoints yet. Deploy a model from Serving.
          </p>
        )}
      </Section>

      <Section
        title="Models"
        description="Registered versions, their aliases and where they are served."
      >
        {models.isPending ? (
          <LoadingRows rows={3} />
        ) : models.isError ? (
          <ErrorBlock error={models.error} />
        ) : models.data.length ? (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Model</TableHead>
                <TableHead>Version</TableHead>
                <TableHead>Aliases</TableHead>
                <TableHead>{project.gate_metric}</TableHead>
                <TableHead>Served by</TableHead>
                <TableHead>Registered</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {models.data.flatMap((m) =>
                [...m.versions].reverse().map((v) => (
                  <TableRow key={`${m.name}-${v.version}`}>
                    <TableCell className="font-medium">{m.name}</TableCell>
                    <TableCell>v{v.version}</TableCell>
                    <TableCell className="flex flex-wrap gap-1">
                      {v.aliases.map((a) => (
                        <Badge key={a} variant="secondary">
                          @{a}
                        </Badge>
                      ))}
                    </TableCell>
                    <TableCell className="tabular-nums">
                      {metric(v.metrics[project.gate_metric])}
                    </TableCell>
                    <TableCell>{v.endpoints.join(", ") || "—"}</TableCell>
                    <TableCell className="text-muted-foreground">
                      {timeAgo(v.created_at)}
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
        ) : (
          <p className="text-xs text-muted-foreground">
            No registered models yet.
          </p>
        )}
      </Section>

      {data.machines.length ? (
        <Section
          title="Machines"
          description="Self-hosted machines and their last reported load."
        >
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Machine</TableHead>
                <TableHead>Status</TableHead>
                <TableHead className="text-right">CPU</TableHead>
                <TableHead className="text-right">Memory</TableHead>
                <TableHead className="text-right">Disk</TableHead>
                <TableHead>Last heartbeat</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.machines.map((m) => (
                <TableRow key={m.id}>
                  <TableCell className="font-medium">{m.name}</TableCell>
                  <TableCell>
                    <StatusDot status={m.status} />
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {m.cpu_percent == null
                      ? "—"
                      : `${m.cpu_percent.toFixed(0)}%`}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {m.memory_percent == null
                      ? "—"
                      : `${m.memory_percent.toFixed(0)}%`}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {m.disk_percent == null
                      ? "—"
                      : `${m.disk_percent.toFixed(0)}%`}
                  </TableCell>
                  <TableCell className="text-muted-foreground">
                    {timeAgo(m.last_heartbeat_at)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Section>
      ) : null}
    </div>
  )
}

function DriftBadge({
  drifted,
  share,
}: {
  drifted: boolean | null
  share: number | null
}) {
  if (drifted == null) {
    return <span className="text-xs text-muted-foreground">not checked</span>
  }
  return drifted ? (
    <Badge variant="destructive">drift · {percent(share)}</Badge>
  ) : (
    <Badge variant="secondary">stable · {percent(share)}</Badge>
  )
}

// --- endpoints --------------------------------------------------------------------------------------

type EndpointSummary = MonitoringOverview["endpoints"][number]

function EndpointPicker({
  endpoints,
  value,
  onChange,
  allowAll = false,
}: {
  endpoints: EndpointSummary[]
  value: string
  onChange: (v: string) => void
  allowAll?: boolean
}) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger className="w-56" aria-label="Endpoint">
        <SelectValue placeholder="Choose an endpoint" />
      </SelectTrigger>
      <SelectContent>
        <SelectGroup>
          {allowAll ? <SelectItem value="all">All endpoints</SelectItem> : null}
          {endpoints.map((e) => (
            <SelectItem key={e.name} value={e.name}>
              {e.name}
            </SelectItem>
          ))}
        </SelectGroup>
      </SelectContent>
    </Select>
  )
}

const WINDOWS = [
  { minutes: 60, label: "1 hour" },
  { minutes: 360, label: "6 hours" },
  { minutes: 1440, label: "24 hours" },
  { minutes: 10080, label: "7 days" },
]

function EndpointsTab({ endpoints }: { endpoints: EndpointSummary[] }) {
  const project = useProject()
  const [chosen, setChosen] = useState("")
  const [minutes, setMinutes] = useState(60)
  const name = chosen || endpoints[0]?.name || ""
  const detail = useQuery({
    queryKey: mk.endpoint(project.slug, name, minutes),
    queryFn: () =>
      api.get<EndpointMetrics>(
        p(
          project.slug,
          `/monitoring/endpoints/${encodeURIComponent(name)}?minutes=${minutes}`
        )
      ),
    enabled: Boolean(name),
    refetchInterval: 30_000,
  })

  if (!endpoints.length) {
    return (
      <EmptyBlock
        icon={Activity01Icon}
        title="No endpoints to watch"
        description="Request rates, latency and predictions appear here once a model is deployed."
      />
    )
  }
  const versionLabel = (s: Series) =>
    s.labels.model_version
      ? `v${s.labels.model_version}`
      : (s.labels.endpoint ?? name)
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <EndpointPicker
          endpoints={endpoints}
          value={name}
          onChange={setChosen}
        />
        <Select
          value={String(minutes)}
          onValueChange={(v) => setMinutes(Number(v))}
        >
          <SelectTrigger className="w-36" aria-label="Window">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectGroup>
              {WINDOWS.map((w) => (
                <SelectItem key={w.minutes} value={String(w.minutes)}>
                  Last {w.label}
                </SelectItem>
              ))}
            </SelectGroup>
          </SelectContent>
        </Select>
        {detail.data ? (
          <span className="flex items-center gap-3 text-xs text-muted-foreground">
            <StatusDot status={detail.data.status} />
            <Meta label="Serving">
              {detail.data.model} v{detail.data.version}
            </Meta>
            <Meta label="Logged (24 h)">
              {detail.data.logged_rows_24h.toLocaleString()} rows
            </Meta>
          </span>
        ) : null}
      </div>
      {detail.isPending ? (
        <LoadingRows />
      ) : detail.isError ? (
        <ErrorBlock error={detail.error} />
      ) : (
        <>
          <div className="grid gap-4 xl:grid-cols-2">
            <ChartCard
              title="Requests per second"
              description="By model version."
            >
              <SeriesChart
                series={detail.data.rps}
                label={versionLabel}
                format={(v) => v.toFixed(2)}
              />
            </ChartCard>
            <ChartCard
              title="Latency"
              description="p50, p95 and p99 per version."
            >
              <SeriesChart
                series={[
                  ...tag(detail.data.p50, "p50"),
                  ...tag(detail.data.p95, "p95"),
                  ...tag(detail.data.p99, "p99"),
                ]}
                label={(s) => `${versionLabel(s)} ${s.labels.__q}`}
                format={seconds}
              />
            </ChartCard>
            <ChartCard
              title="Error rate"
              description="Share of requests answered with an error."
            >
              <SeriesChart
                series={detail.data.error_rate}
                label={versionLabel}
                format={(v) => percent(v, 1)}
              />
            </ChartCard>
            <ChartCard
              title="Predictions"
              description="What the model answered in this window."
            >
              <PredictionBars
                classes={detail.data.prediction_classes}
                buckets={detail.data.prediction_buckets}
              />
            </ChartCard>
          </div>
          <EndpointSettingsCard name={name} settings={detail.data.settings} />
        </>
      )}
    </div>
  )
}

function tag(series: Series[], q: string): Series[] {
  return series.map((s) => ({ ...s, labels: { ...s.labels, __q: q } }))
}

function ChartCard({
  title,
  description,
  children,
}: {
  title: string
  description: string
  children: React.ReactNode
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        <CardDescription>{description}</CardDescription>
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  )
}

function PredictionBars({
  classes,
  buckets,
}: {
  classes: EndpointMetrics["prediction_classes"]
  buckets: EndpointMetrics["prediction_buckets"]
}) {
  const rows = classes.length
    ? classes
        .map((c) => ({ label: c.labels.value ?? "?", count: c.value }))
        .sort((a, b) => b.count - a.count)
    : buckets
        .map((b) => ({ label: `≤ ${b.labels.le}`, count: b.value }))
        .filter((b) => b.label !== "≤ +Inf")
  const config = {
    count: { label: "Predictions", color: "var(--chart-1)" },
  } satisfies ChartConfig
  if (!rows.length || rows.every((r) => !r.count)) {
    return (
      <p className="py-10 text-center text-xs text-muted-foreground">
        No predictions in this window.
      </p>
    )
  }
  return (
    <ChartContainer config={config} className="aspect-auto h-48 w-full">
      <BarChart data={rows} margin={{ left: 4, right: 8, top: 8 }}>
        <CartesianGrid vertical={false} />
        <XAxis
          dataKey="label"
          tickLine={false}
          axisLine={false}
          tickMargin={8}
        />
        <YAxis tickLine={false} axisLine={false} width={40} />
        <ChartTooltip content={<ChartTooltipContent />} />
        <Bar
          dataKey="count"
          fill="var(--color-count)"
          radius={3}
          maxBarSize={48}
        />
      </BarChart>
    </ChartContainer>
  )
}

function EndpointSettingsCard({
  name,
  settings,
}: {
  name: string
  settings: EndpointMetrics["settings"]
}) {
  const project = useProject()
  const queryClient = useQueryClient()
  const admin = project.role === "admin"
  const [rate, setRate] = useState(String(settings.sample_rate))
  const [pii, setPii] = useState(settings.pii_fields.join(", "))
  const [driftOn, setDriftOn] = useState(settings.drift_enabled)
  const save = useMutation({
    mutationFn: () =>
      api.put(
        p(
          project.slug,
          `/monitoring/endpoints/${encodeURIComponent(name)}/settings`
        ),
        {
          sample_rate: Number(rate),
          pii_fields: pii
            .split(",")
            .map((f) => f.trim())
            .filter(Boolean),
          drift_enabled: driftOn,
        }
      ),
    onSuccess: () => {
      toast.success("Saved. The endpoint restarts with the new settings.")
      queryClient.invalidateQueries({ queryKey: mk.all(project.slug) })
    },
    onError: (e) => toast.error(e.message),
  })
  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    save.mutate()
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle>Inference logging</CardTitle>
        <CardDescription>
          A sample of requests and predictions is stored for drift checks.
          Values in PII columns are replaced by a hash before they leave the
          endpoint.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={onSubmit}>
          <FieldGroup className="grid gap-4 md:grid-cols-[10rem_1fr_auto_auto] md:items-end">
            <Field>
              <FieldLabel htmlFor="sample-rate">Sample rate</FieldLabel>
              <Input
                id="sample-rate"
                type="number"
                min={0}
                max={1}
                step={0.05}
                value={rate}
                disabled={!admin}
                onChange={(e) => setRate(e.target.value)}
              />
            </Field>
            <Field>
              <FieldLabel htmlFor="pii">PII columns</FieldLabel>
              <Input
                id="pii"
                placeholder="email, phone"
                value={pii}
                disabled={!admin}
                onChange={(e) => setPii(e.target.value)}
              />
            </Field>
            <Field orientation="horizontal">
              <Switch
                id="drift-on"
                checked={driftOn}
                disabled={!admin}
                onCheckedChange={setDriftOn}
              />
              <FieldLabel htmlFor="drift-on">Hourly drift check</FieldLabel>
            </Field>
            <Button type="submit" disabled={!admin || save.isPending}>
              Save
            </Button>
          </FieldGroup>
        </form>
        {!admin ? (
          <p className="mt-3 text-xs text-muted-foreground">
            Only project admins can change these settings.
          </p>
        ) : null}
      </CardContent>
    </Card>
  )
}

// --- drift ------------------------------------------------------------------------------------------

function DriftTab({ endpoints }: { endpoints: EndpointSummary[] }) {
  const project = useProject()
  const queryClient = useQueryClient()
  const [chosen, setChosen] = useState("all")
  const [open, setOpen] = useState<string | null>(null)
  const reports = useQuery({
    queryKey: mk.drift(project.slug, chosen),
    queryFn: () =>
      api.get<{ reports: DriftReport[] }>(
        p(
          project.slug,
          `/monitoring/drift${chosen === "all" ? "" : `?endpoint=${encodeURIComponent(chosen)}`}`
        )
      ),
    refetchInterval: 30_000,
  })
  const run = useMutation({
    mutationFn: (name: string) =>
      api.post<{ run_id: string }>(
        p(project.slug, `/monitoring/drift/${encodeURIComponent(name)}/run`)
      ),
    onSuccess: (r) => {
      toast.success(`Drift check started (run ${shortId(r.run_id)}).`)
      queryClient.invalidateQueries({
        queryKey: mk.drift(project.slug, chosen),
      })
    },
    onError: (e) => toast.error(e.message),
  })
  const openReport = useMutation({
    mutationFn: (id: string) =>
      api.get<DriftReport & { report_url?: string }>(
        p(project.slug, `/monitoring/drift/${id}`)
      ),
    onSuccess: (r) => {
      if (r.report_url) window.open(r.report_url, "_blank", "noopener")
      else toast.error("This check has no HTML report.")
    },
    onError: (e) => toast.error(e.message),
  })
  const selected = reports.data?.reports.find((r) => r.id === open)

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <EndpointPicker
          endpoints={endpoints}
          value={chosen}
          onChange={setChosen}
          allowAll
        />
        <Button
          variant="outline"
          disabled={chosen === "all" || run.isPending}
          onClick={() => run.mutate(chosen)}
          title={chosen === "all" ? "Choose an endpoint first" : undefined}
        >
          <Icon icon={PlayIcon} data-icon="inline-start" />
          Check drift now
        </Button>
        <span className="text-xs text-muted-foreground">
          Compares the logged requests of the last day with the model&apos;s
          training dataset.
        </span>
      </div>
      {reports.isPending ? (
        <LoadingRows />
      ) : reports.isError ? (
        <ErrorBlock error={reports.error} />
      ) : reports.data.reports.length ? (
        <div className="grid gap-4 xl:grid-cols-[1.4fr_1fr]">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Checked</TableHead>
                <TableHead>Endpoint</TableHead>
                <TableHead className="text-right">Rows</TableHead>
                <TableHead>Result</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {reports.data.reports.map((r) => (
                <TableRow
                  key={r.id}
                  data-state={open === r.id ? "selected" : undefined}
                  className="cursor-pointer"
                  onClick={() => setOpen(r.id)}
                >
                  <TableCell title={formatDate(r.created_at)}>
                    {timeAgo(r.created_at)}
                  </TableCell>
                  <TableCell>
                    {r.endpoint}{" "}
                    <span className="text-muted-foreground">
                      v{r.model_version}
                    </span>
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {r.current_rows.toLocaleString()} /{" "}
                    {r.reference_rows.toLocaleString()}
                  </TableCell>
                  <TableCell>
                    <DriftBadge
                      drifted={r.dataset_drift}
                      share={r.drift_share}
                    />
                  </TableCell>
                  <TableCell className="text-right">
                    {r.has_report ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={(e) => {
                          e.stopPropagation()
                          openReport.mutate(r.id)
                        }}
                      >
                        Report
                      </Button>
                    ) : null}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <Card>
            <CardHeader>
              <CardTitle>Features</CardTitle>
              <CardDescription>
                {selected
                  ? `Check of ${formatDate(selected.created_at)} against ${selected.reference}.`
                  : "Select a check to see each feature."}
              </CardDescription>
            </CardHeader>
            <CardContent>
              {selected ? (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Feature</TableHead>
                      <TableHead>Test</TableHead>
                      <TableHead className="text-right">Score</TableHead>
                      <TableHead />
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {Object.entries(selected.features)
                      .sort(([, a], [, b]) => b.score - a.score)
                      .map(([feature, f]) => (
                        <TableRow key={feature}>
                          <TableCell className="font-medium">
                            {feature}
                          </TableCell>
                          <TableCell className="text-muted-foreground">
                            {f.method}
                          </TableCell>
                          <TableCell className="text-right tabular-nums">
                            {f.score.toFixed(3)}
                          </TableCell>
                          <TableCell>
                            {f.drifted ? (
                              <Badge variant="destructive">drifted</Badge>
                            ) : null}
                          </TableCell>
                        </TableRow>
                      ))}
                  </TableBody>
                </Table>
              ) : null}
            </CardContent>
          </Card>
        </div>
      ) : (
        <EmptyBlock
          icon={Activity01Icon}
          title="No drift checks yet"
          description="Endpoints are checked every hour once they have logged at least 30 requests in a day. You can also start a check here."
        />
      )}
    </div>
  )
}

// --- logs -------------------------------------------------------------------------------------------

const KINDS = ["job", "notebook", "serving", "build", "drift"]

function LogsTab({
  endpoints,
  enabled,
}: {
  endpoints: EndpointSummary[]
  enabled: boolean
}) {
  const project = useProject()
  const [form, setForm] = useState({
    q: "",
    run: "",
    endpoint: "all",
    kind: "all",
    minutes: "60",
  })
  const [search, setSearch] = useState(form)
  const logs = useQuery({
    queryKey: ["monitoring", project.slug, "logs", search],
    queryFn: () => {
      const qs = new URLSearchParams({ minutes: search.minutes, limit: "500" })
      if (search.q) qs.set("q", search.q)
      if (search.run) qs.set("run", search.run.trim())
      if (search.endpoint !== "all") qs.set("endpoint", search.endpoint)
      if (search.kind !== "all") qs.set("kind", search.kind)
      return api.get<LogsOut>(p(project.slug, `/monitoring/logs?${qs}`))
    },
    enabled,
  })
  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    setSearch({ ...form })
  }
  if (!enabled) {
    return (
      <EmptyBlock
        icon={Search01Icon}
        title="Log search is not set up here"
        description="This installation has no Loki. Each run's own log is still on its page."
      />
    )
  }
  return (
    <div className="flex flex-col gap-4">
      <form onSubmit={onSubmit} className="flex flex-wrap items-end gap-2">
        <Input
          className="w-64"
          placeholder="Text to find"
          aria-label="Text to find"
          value={form.q}
          onChange={(e) => setForm({ ...form, q: e.target.value })}
        />
        <Input
          className="w-72 font-mono"
          placeholder="Run ID"
          aria-label="Run ID"
          value={form.run}
          onChange={(e) => setForm({ ...form, run: e.target.value })}
        />
        <Select
          value={form.endpoint}
          onValueChange={(v) => setForm({ ...form, endpoint: v })}
        >
          <SelectTrigger className="w-44" aria-label="Endpoint">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectGroup>
              <SelectItem value="all">Any endpoint</SelectItem>
              {endpoints.map((e) => (
                <SelectItem key={e.name} value={e.name}>
                  {e.name}
                </SelectItem>
              ))}
            </SelectGroup>
          </SelectContent>
        </Select>
        <Select
          value={form.kind}
          onValueChange={(v) => setForm({ ...form, kind: v })}
        >
          <SelectTrigger className="w-36" aria-label="Kind">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectGroup>
              <SelectItem value="all">Any kind</SelectItem>
              {KINDS.map((k) => (
                <SelectItem key={k} value={k}>
                  {k}
                </SelectItem>
              ))}
            </SelectGroup>
          </SelectContent>
        </Select>
        <Select
          value={form.minutes}
          onValueChange={(v) => setForm({ ...form, minutes: v })}
        >
          <SelectTrigger className="w-36" aria-label="Window">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectGroup>
              {WINDOWS.map((w) => (
                <SelectItem key={w.minutes} value={String(w.minutes)}>
                  Last {w.label}
                </SelectItem>
              ))}
            </SelectGroup>
          </SelectContent>
        </Select>
        <Button type="submit">
          <Icon icon={Search01Icon} data-icon="inline-start" />
          Search
        </Button>
      </form>
      {logs.isPending ? (
        <LoadingRows />
      ) : logs.isError ? (
        <ErrorBlock
          error={logs.error}
          title={
            logs.error instanceof ApiError && logs.error.status === 422
              ? "Check the filters"
              : "Search failed"
          }
        />
      ) : logs.data.error ? (
        <ErrorBlock error={logs.data.error} title="Log search is unavailable" />
      ) : logs.data.lines.length ? (
        <div className="max-h-[60vh] overflow-auto rounded-md border bg-surface font-mono text-xs">
          {logs.data.lines.map((l, i) => (
            <div
              key={`${l.ts}-${i}`}
              className="flex gap-3 border-b px-3 py-1 last:border-b-0"
            >
              <span className="shrink-0 text-muted-foreground">
                {new Date(l.ts * 1000).toLocaleTimeString()}
              </span>
              <span
                className="w-40 shrink-0 truncate text-muted-foreground"
                title={l.pod ?? undefined}
              >
                {l.endpoint || l.kind || l.container}
                {l.run_id ? ` · ${shortId(l.run_id)}` : ""}
              </span>
              <span className="break-all whitespace-pre-wrap">{l.line}</span>
            </div>
          ))}
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">
          No log lines match in this window.
        </p>
      )}
    </div>
  )
}

// --- alerts -----------------------------------------------------------------------------------------

const KIND_LABELS: Record<string, string> = {
  latency_p95: "p95 latency above (seconds)",
  error_rate: "Error rate above (0–1)",
  drift: "Drifted feature share above (0–1)",
  job_failure: "A job fails",
  machine_offline: "A machine goes offline",
}
const ENDPOINT_KINDS = new Set(["latency_p95", "error_rate", "drift"])
const CHANNELS = ["none", "slack", "discord", "webhook", "email"]

function AlertsTab({ endpoints }: { endpoints: EndpointSummary[] }) {
  const project = useProject()
  const queryClient = useQueryClient()
  const admin = project.role === "admin"
  const [creating, setCreating] = useState(false)
  const alerts = useQuery({
    queryKey: mk.alerts(project.slug),
    queryFn: () => api.get<AlertsOut>(p(project.slug, "/monitoring/alerts")),
    refetchInterval: 30_000,
  })
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: mk.all(project.slug) })
  const toggle = useMutation({
    mutationFn: (r: AlertRule) =>
      api.patch(p(project.slug, `/monitoring/alerts/${r.id}`), {
        enabled: !r.enabled,
      }),
    onSuccess: refresh,
    onError: (e) => toast.error(e.message),
  })
  const remove = useMutation({
    mutationFn: (r: AlertRule) =>
      api.delete(p(project.slug, `/monitoring/alerts/${r.id}`)),
    onSuccess: () => {
      toast.success("Alert rule deleted.")
      refresh()
    },
    onError: (e) => toast.error(e.message),
  })

  if (alerts.isPending) return <LoadingRows />
  if (alerts.isError) return <ErrorBlock error={alerts.error} />
  const { rules, firing } = alerts.data
  return (
    <div className="flex flex-col gap-6">
      {firing.length ? (
        <Alert variant="destructive">
          <Icon icon={Notification03Icon} />
          <AlertTitle>
            {firing.length === 1
              ? "1 alert is firing"
              : `${firing.length} alerts are firing`}
          </AlertTitle>
          <AlertDescription>
            <ul className="list-disc pl-4">
              {firing.map((f, i) => (
                <li key={i}>
                  {rules.find((r) => r.id === f.rule || r.name === f.rule)
                    ?.name ?? f.alert}
                  {f.endpoint ? ` on ${f.endpoint}` : ""}
                  {f.machine ? ` (${f.machine})` : ""}
                </li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      ) : null}
      <Section
        title="Alert rules"
        description="Evaluated by Prometheus every minute; notifications go only to this project's channels."
        actions={
          admin ? (
            <Button size="sm" onClick={() => setCreating(true)}>
              New rule
            </Button>
          ) : null
        }
      >
        {rules.length ? (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Name</TableHead>
                <TableHead>Condition</TableHead>
                <TableHead>For</TableHead>
                <TableHead>Notify</TableHead>
                <TableHead>On</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {rules.map((r) => (
                <TableRow key={r.id}>
                  <TableCell className="font-medium">
                    {r.name}
                    {r.sync_error ? (
                      <p className="text-xs text-destructive">{r.sync_error}</p>
                    ) : null}
                  </TableCell>
                  <TableCell>{r.description}</TableCell>
                  <TableCell>{r.for_minutes} min</TableCell>
                  <TableCell>
                    {r.channel === "none"
                      ? "Shown here only"
                      : `${r.channel}${r.target_hint ? ` · ${r.target_hint}` : ""}`}
                  </TableCell>
                  <TableCell>
                    <Switch
                      checked={r.enabled}
                      disabled={!admin || toggle.isPending}
                      onCheckedChange={() => toggle.mutate(r)}
                      aria-label={`Enable ${r.name}`}
                    />
                  </TableCell>
                  <TableCell className="text-right">
                    {admin ? (
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        aria-label={`Delete ${r.name}`}
                        onClick={() => remove.mutate(r)}
                      >
                        <Icon icon={Delete02Icon} />
                      </Button>
                    ) : null}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        ) : (
          <EmptyBlock
            icon={Notification03Icon}
            title="No alert rules"
            description="Get told when an endpoint slows down, fails, drifts, a job fails or a machine goes offline."
          />
        )}
      </Section>
      <NewRuleDialog
        open={creating}
        onOpenChange={setCreating}
        endpoints={endpoints}
        onCreated={refresh}
      />
    </div>
  )
}

function NewRuleDialog({
  open,
  onOpenChange,
  endpoints,
  onCreated,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  endpoints: EndpointSummary[]
  onCreated: () => void
}) {
  const project = useProject()
  const [form, setForm] = useState({
    name: "",
    kind: "latency_p95",
    endpoint: endpoints[0]?.name ?? "",
    threshold: "0.5",
    for_minutes: "5",
    channel: "none",
    target: "",
  })
  const needsEndpoint = ENDPOINT_KINDS.has(form.kind)
  const create = useMutation({
    mutationFn: () =>
      api.post(p(project.slug, "/monitoring/alerts"), {
        name: form.name,
        kind: form.kind,
        endpoint: needsEndpoint ? form.endpoint || null : null,
        threshold: Number(form.threshold || 0),
        for_minutes: Number(form.for_minutes || 0),
        channel: form.channel,
        target: form.channel === "none" ? null : form.target,
      }),
    onSuccess: () => {
      toast.success("Alert rule created.")
      onOpenChange(false)
      onCreated()
    },
    onError: (e) => toast.error(e.message),
  })
  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    create.mutate()
  }
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <form onSubmit={onSubmit} className="flex flex-col gap-4">
          <DialogHeader>
            <DialogTitle>New alert rule</DialogTitle>
            <DialogDescription>
              Alerts for this project go only to the channel you choose here.
            </DialogDescription>
          </DialogHeader>
          <FieldGroup>
            <Field>
              <FieldLabel htmlFor="rule-name">Name</FieldLabel>
              <Input
                id="rule-name"
                required
                maxLength={60}
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
              />
            </Field>
            <Field>
              <FieldLabel>When</FieldLabel>
              <Select
                value={form.kind}
                onValueChange={(v) => setForm({ ...form, kind: v })}
              >
                <SelectTrigger aria-label="Condition">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    {Object.entries(KIND_LABELS).map(([k, label]) => (
                      <SelectItem key={k} value={k}>
                        {label}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
            </Field>
            {needsEndpoint ? (
              <div className="grid grid-cols-2 gap-3">
                <Field>
                  <FieldLabel>Endpoint</FieldLabel>
                  <EndpointPicker
                    endpoints={endpoints}
                    value={form.endpoint}
                    onChange={(v) => setForm({ ...form, endpoint: v })}
                  />
                </Field>
                <Field>
                  <FieldLabel htmlFor="rule-threshold">Threshold</FieldLabel>
                  <Input
                    id="rule-threshold"
                    type="number"
                    step="any"
                    min={0}
                    value={form.threshold}
                    onChange={(e) =>
                      setForm({ ...form, threshold: e.target.value })
                    }
                  />
                </Field>
              </div>
            ) : null}
            <div className="grid grid-cols-2 gap-3">
              <Field>
                <FieldLabel htmlFor="rule-for">For (minutes)</FieldLabel>
                <Input
                  id="rule-for"
                  type="number"
                  min={0}
                  max={1440}
                  value={form.for_minutes}
                  onChange={(e) =>
                    setForm({ ...form, for_minutes: e.target.value })
                  }
                />
              </Field>
              <Field>
                <FieldLabel>Notify</FieldLabel>
                <Select
                  value={form.channel}
                  onValueChange={(v) => setForm({ ...form, channel: v })}
                >
                  <SelectTrigger aria-label="Channel">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {CHANNELS.map((c) => (
                        <SelectItem key={c} value={c}>
                          {c === "none" ? "Show here only" : c}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </Field>
            </div>
            {form.channel !== "none" ? (
              <Field>
                <FieldLabel htmlFor="rule-target">
                  {form.channel === "email" ? "Email address" : "Webhook URL"}
                </FieldLabel>
                <Input
                  id="rule-target"
                  required
                  type={form.channel === "email" ? "email" : "url"}
                  value={form.target}
                  onChange={(e) => setForm({ ...form, target: e.target.value })}
                />
              </Field>
            ) : null}
          </FieldGroup>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={create.isPending}>
              Create rule
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
