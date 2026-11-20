import { useMutation, useQuery } from "@tanstack/react-query"
import { useMemo, useState, type FormEvent } from "react"
import { Link, useNavigate, useParams, useSearchParams } from "react-router"
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell as BarCell,
  XAxis,
  YAxis,
} from "recharts"
import { toast } from "sonner"
import { CubeIcon, TestTube01Icon } from "@hugeicons/core-free-icons"

import { Icon } from "@/components/app/icon"
import { PageBody, PageHeader, Section } from "@/components/app/page"
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/app/states"
import { StatusDot } from "@/components/app/status"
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
import { Checkbox } from "@/components/ui/checkbox"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  Field,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
} from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Spinner } from "@/components/ui/spinner"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { api, p } from "@/lib/api"
import { duration, metric, plural, timeAgo } from "@/lib/format"
import { useProject } from "@/lib/project"
import { queries } from "@/lib/queries"
import { qk, queryClient } from "@/lib/query"
import type { MlflowRun } from "@/lib/types"
import { cn } from "@/lib/utils"

const MLFLOW_STATUS: Record<string, string> = {
  RUNNING: "running",
  SCHEDULED: "scheduled",
  FINISHED: "succeeded",
  FAILED: "failed",
  KILLED: "cancelled",
}
const MAX_METRIC_COLUMNS = 6
const MAX_PARAM_COLUMNS = 4
const PALETTE = [
  "var(--chart-1)",
  "var(--chart-2)",
  "var(--chart-3)",
  "var(--chart-4)",
  "var(--chart-5)",
]

export default function ExperimentPage() {
  const { experimentId = "" } = useParams()
  const project = useProject()
  const slug = project.slug
  const [params] = useSearchParams()
  const experiments = useQuery(queries.experiments(slug))
  const runs = useQuery({
    ...queries.experimentRuns(slug, experimentId),
    refetchInterval: 15_000,
  })
  const [selected, setSelected] = useState<Set<string>>(
    () => new Set(params.get("run") ? [params.get("run")!] : [])
  )
  const [registering, setRegistering] = useState<MlflowRun | null>(null)
  const experiment = experiments.data?.experiments.find(
    (e) => e.id === experimentId
  )

  const { metricKeys, paramKeys } = useMemo(() => {
    const metricCount = new Map<string, number>()
    const paramCount = new Map<string, number>()
    for (const run of runs.data ?? []) {
      for (const key of Object.keys(run.metrics))
        metricCount.set(key, (metricCount.get(key) ?? 0) + 1)
      for (const key of Object.keys(run.params))
        paramCount.set(key, (paramCount.get(key) ?? 0) + 1)
    }
    const byUse = (m: Map<string, number>) =>
      [...m.entries()]
        .toSorted((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
        .map(([k]) => k)
    return { metricKeys: byUse(metricCount), paramKeys: byUse(paramCount) }
  }, [runs.data])

  const toggle = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  const chosen = (runs.data ?? []).filter((r) => selected.has(r.run_id))

  return (
    <>
      <PageHeader
        crumbs={[
          { label: "Experiments", to: `/p/${slug}/experiments` },
          { label: experiment?.name ?? experimentId },
        ]}
        title={experiment?.name ?? "Experiment"}
        description={
          experiment ? (
            <span className="font-mono text-xs">{experiment.path}</span>
          ) : null
        }
        meta={runs.data ? <span>{plural(runs.data.length, "run")}</span> : null}
      />
      <PageBody>
        {runs.isPending ? (
          <LoadingRows rows={6} />
        ) : runs.error ? (
          <ErrorBlock error={runs.error} />
        ) : runs.data.length === 0 ? (
          <EmptyBlock
            icon={TestTube01Icon}
            title="No runs in this experiment"
          />
        ) : (
          <>
            <Section
              title="Runs"
              description="Select runs to compare their metrics."
              actions={
                selected.size > 0 ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setSelected(new Set())}
                  >
                    Clear selection
                  </Button>
                ) : null
              }
            >
              <div className="scrollbar-thin overflow-x-auto rounded-lg border bg-card">
                <Table>
                  <TableHeader>
                    <TableRow className="bg-muted/40 hover:bg-muted/40">
                      <TableHead className="w-8">
                        <span className="sr-only">Select</span>
                      </TableHead>
                      <TableHead>Run</TableHead>
                      <TableHead>Status</TableHead>
                      <TableHead>Started</TableHead>
                      <TableHead>Duration</TableHead>
                      {metricKeys.slice(0, MAX_METRIC_COLUMNS).map((key) => (
                        <TableHead key={`m-${key}`} className="text-right">
                          <span
                            className={cn(
                              "font-mono text-[11px]",
                              key === project.gate_metric && "text-primary"
                            )}
                          >
                            {key}
                          </span>
                        </TableHead>
                      ))}
                      {paramKeys.slice(0, MAX_PARAM_COLUMNS).map((key) => (
                        <TableHead key={`p-${key}`}>
                          <span className="font-mono text-[11px] font-normal">
                            {key}
                          </span>
                        </TableHead>
                      ))}
                      <TableHead className="w-28">
                        <span className="sr-only">Actions</span>
                      </TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {runs.data.map((run) => (
                      <TableRow
                        key={run.run_id}
                        data-state={
                          selected.has(run.run_id) ? "selected" : undefined
                        }
                      >
                        <TableCell>
                          <Checkbox
                            checked={selected.has(run.run_id)}
                            onCheckedChange={() => toggle(run.run_id)}
                            aria-label={`Select ${run.run_name}`}
                          />
                        </TableCell>
                        <TableCell className="max-w-56">
                          <div className="flex flex-col">
                            <span className="truncate font-medium">
                              {run.run_name || run.run_id.slice(0, 8)}
                            </span>
                            {run.tags["mb.run_id"] ? (
                              <Link
                                to={`/p/${slug}/runs/${run.tags["mb.run_id"]}`}
                                className="text-[11px] text-primary hover:underline"
                              >
                                Job run
                              </Link>
                            ) : (
                              <span className="font-mono text-[11px] text-muted-foreground">
                                {run.run_id.slice(0, 8)}
                              </span>
                            )}
                          </div>
                        </TableCell>
                        <TableCell>
                          <StatusDot
                            status={MLFLOW_STATUS[run.status] ?? "queued"}
                            label={run.status.toLowerCase()}
                          />
                        </TableCell>
                        <TableCell className="text-muted-foreground">
                          {timeAgo(run.start_time)}
                        </TableCell>
                        <TableCell className="text-muted-foreground tabular">
                          {run.start_time
                            ? duration(
                                run.start_time,
                                run.end_time ?? undefined
                              )
                            : "—"}
                        </TableCell>
                        {metricKeys.slice(0, MAX_METRIC_COLUMNS).map((key) => (
                          <TableCell
                            key={`m-${key}`}
                            className="text-right font-mono text-xs tabular"
                          >
                            {metric(run.metrics[key])}
                          </TableCell>
                        ))}
                        {paramKeys.slice(0, MAX_PARAM_COLUMNS).map((key) => (
                          <TableCell
                            key={`p-${key}`}
                            className="max-w-32 truncate font-mono text-xs text-muted-foreground"
                          >
                            {run.params[key] ?? "—"}
                          </TableCell>
                        ))}
                        <TableCell>
                          {run.status === "FINISHED" ? (
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => setRegistering(run)}
                            >
                              <Icon icon={CubeIcon} data-icon="inline-start" />
                              Register
                            </Button>
                          ) : null}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            </Section>
            {chosen.length > 0 ? (
              <ComparePanel
                runs={chosen}
                metricKeys={metricKeys}
                paramKeys={paramKeys}
                gateMetric={project.gate_metric}
              />
            ) : null}
          </>
        )}
      </PageBody>
      <RegisterDialog
        slug={slug}
        run={registering}
        onClose={() => setRegistering(null)}
      />
    </>
  )
}

function ComparePanel({
  runs,
  metricKeys,
  paramKeys,
  gateMetric,
}: {
  runs: MlflowRun[]
  metricKeys: string[]
  paramKeys: string[]
  gateMetric: string
}) {
  const available = metricKeys.filter((key) =>
    runs.some((r) => r.metrics[key] !== undefined)
  )
  const [choice, setChoice] = useState<string | null>(null)
  const key =
    choice && available.includes(choice)
      ? choice
      : available.includes(gateMetric)
        ? gateMetric
        : (available[0] ?? "")
  const data = runs.map((run, i) => ({
    run: run.run_name || run.run_id.slice(0, 8),
    value: run.metrics[key] ?? null,
    fill: PALETTE[i % PALETTE.length],
  }))
  const config = {
    value: { label: key, color: "var(--chart-1)" },
  } satisfies ChartConfig
  const differing = paramKeys.filter(
    (k) => new Set(runs.map((r) => r.params[k] ?? "")).size > 1
  )
  return (
    <div className="grid gap-4 xl:grid-cols-[1.3fr_1fr]">
      <Card>
        <CardHeader className="flex-row items-center justify-between gap-4">
          <div className="flex flex-col gap-1">
            <CardTitle>Comparing {plural(runs.length, "run")}</CardTitle>
            <CardDescription>Final value of the chosen metric.</CardDescription>
          </div>
          <Select value={key} onValueChange={setChoice}>
            <SelectTrigger className="w-48" aria-label="Metric">
              <SelectValue placeholder="Metric" />
            </SelectTrigger>
            <SelectContent>
              <SelectGroup>
                {available.map((m) => (
                  <SelectItem key={m} value={m}>
                    {m}
                  </SelectItem>
                ))}
              </SelectGroup>
            </SelectContent>
          </Select>
        </CardHeader>
        <CardContent>
          {available.length === 0 ? (
            <p className="text-xs text-muted-foreground">
              The selected runs have no metrics.
            </p>
          ) : (
            <ChartContainer config={config} className="aspect-auto h-56 w-full">
              <BarChart data={data} margin={{ left: 4, right: 8, top: 8 }}>
                <CartesianGrid vertical={false} />
                <XAxis
                  dataKey="run"
                  tickLine={false}
                  axisLine={false}
                  tickMargin={8}
                  interval={0}
                  tickFormatter={(v: string) =>
                    v.length > 14 ? `${v.slice(0, 13)}…` : v
                  }
                />
                <YAxis
                  tickLine={false}
                  axisLine={false}
                  width={48}
                  tickFormatter={(v: number) => metric(v)}
                />
                <ChartTooltip
                  cursor={false}
                  content={<ChartTooltipContent hideLabel={false} />}
                />
                <Bar dataKey="value" radius={4} maxBarSize={56}>
                  {data.map((d) => (
                    <BarCell key={d.run} fill={d.fill} />
                  ))}
                </Bar>
              </BarChart>
            </ChartContainer>
          )}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>What changed</CardTitle>
          <CardDescription>
            {runs.length < 2
              ? "Select another run to see which parameters differ."
              : differing.length
                ? "Parameters that differ between the selected runs."
                : "The selected runs use the same parameters."}
          </CardDescription>
        </CardHeader>
        <CardContent>
          {differing.length ? (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Parameter</TableHead>
                  {runs.map((r) => (
                    <TableHead key={r.run_id} className="max-w-24 truncate">
                      {r.run_name || r.run_id.slice(0, 8)}
                    </TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {differing.slice(0, 12).map((k) => (
                  <TableRow key={k}>
                    <TableCell className="font-mono text-xs">{k}</TableCell>
                    {runs.map((r) => (
                      <TableCell key={r.run_id} className="font-mono text-xs">
                        {r.params[k] ?? "—"}
                      </TableCell>
                    ))}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ) : null}
        </CardContent>
      </Card>
    </div>
  )
}

function RegisterDialog({
  slug,
  run,
  onClose,
}: {
  slug: string
  run: MlflowRun | null
  onClose: () => void
}) {
  return (
    <Dialog
      open={run !== null}
      onOpenChange={(open) => (open ? undefined : onClose())}
    >
      <DialogContent className="sm:max-w-md">
        {run ? (
          <RegisterForm
            key={run.run_id}
            slug={slug}
            run={run}
            onClose={onClose}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  )
}

function RegisterForm({
  slug,
  run,
  onClose,
}: {
  slug: string
  run: MlflowRun
  onClose: () => void
}) {
  const navigate = useNavigate()
  const models = useQuery(queries.models(slug))
  const [name, setName] = useState(
    () =>
      run.tags["mlflow.runName"]
        ?.replace(/[^A-Za-z0-9_-]/g, "-")
        .slice(0, 40) || "model"
  )
  const [artifactPath, setArtifactPath] = useState("model")
  const register = useMutation({
    mutationFn: () =>
      api.post<{ name: string; version: string }>(p(slug, "/models"), {
        name,
        run_id: run.run_id,
        artifact_path: artifactPath,
      }),
    onSuccess: (out) => {
      void queryClient.invalidateQueries({ queryKey: qk.models(slug) })
      toast.success(`Registered ${out.name} version ${out.version}.`, {
        action: {
          label: "Open",
          onClick: () => navigate(`/p/${slug}/models/${out.name}`),
        },
      })
      onClose()
    },
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    register.mutate()
  }
  return (
    <form onSubmit={submit} className="flex flex-col gap-5">
      <DialogHeader>
        <DialogTitle>Register model</DialogTitle>
        <DialogDescription>
          Creates a new version from run{" "}
          {run.run_name || run.run_id.slice(0, 8)}. Its code, data and image
          versions are recorded with it.
        </DialogDescription>
      </DialogHeader>
      <FieldGroup>
        <Field data-invalid={register.isError || undefined}>
          <FieldLabel htmlFor="model-name">Model</FieldLabel>
          <Input
            id="model-name"
            list="existing-models"
            required
            value={name}
            onChange={(e) => setName(e.target.value)}
            aria-invalid={register.isError || undefined}
          />
          <datalist id="existing-models">
            {(models.data ?? []).map((m) => (
              <option key={m.name} value={m.name} />
            ))}
          </datalist>
          {register.error ? (
            <FieldError>{register.error.message}</FieldError>
          ) : (
            <FieldDescription>
              Pick an existing model to add a version, or type a new name.
            </FieldDescription>
          )}
        </Field>
        <Field>
          <FieldLabel htmlFor="artifact-path">Artifact path</FieldLabel>
          <Input
            id="artifact-path"
            className="font-mono"
            value={artifactPath}
            onChange={(e) => setArtifactPath(e.target.value)}
          />
          <FieldDescription>
            Where the run logged the model, e.g. mlflow.sklearn.log_model(model,
            name="model").
          </FieldDescription>
        </Field>
      </FieldGroup>
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" disabled={register.isPending}>
          {register.isPending ? <Spinner data-icon="inline-start" /> : null}
          Register
        </Button>
      </DialogFooter>
    </form>
  )
}
