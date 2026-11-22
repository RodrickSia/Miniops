import { useQuery } from "@tanstack/react-query"
import type { ReactNode } from "react"
import { Link } from "react-router"
import {
  ArrowRight01Icon,
  CpuIcon,
  CubeIcon,
  Database01Icon,
  Notebook01Icon,
  Rocket01Icon,
  WorkflowSquare10Icon,
} from "@hugeicons/core-free-icons"

import { Icon, type IconSvgElement } from "@/components/app/icon"
import { PageBody, PageHeader, Section } from "@/components/app/page"
import { RunsTable } from "@/components/app/runs-table"
import { EmptyBlock, LoadingRows } from "@/components/app/states"
import { StatusDot } from "@/components/app/status"
import { Badge } from "@/components/ui/badge"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Progress } from "@/components/ui/progress"
import { metric } from "@/lib/format"
import { useProject } from "@/lib/project"
import { queries } from "@/lib/queries"

export default function OverviewPage() {
  const project = useProject()
  const slug = project.slug
  const runs = useQuery({
    ...queries.runs(slug, { kind: "job", limit: 8 }),
    refetchInterval: 10_000,
  })
  const items = useQuery(queries.workspace(slug))
  const datasets = useQuery(queries.datasets(slug))
  const models = useQuery(queries.models(slug))
  const deployments = useQuery(queries.deployments(slug))
  const compute = useQuery(queries.compute(slug))

  const notebooks = items.data?.filter((i) => i.type === "notebook").length
  const base = `/p/${slug}`

  return (
    <>
      <PageHeader
        title={project.name}
        description={
          project.description ||
          "Your team's notebooks, data, experiments and endpoints."
        }
        actions={<Badge variant="secondary">{project.role}</Badge>}
      />
      <PageBody>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <Stat
            icon={Notebook01Icon}
            label="Notebooks"
            value={notebooks}
            to={`${base}/workspace`}
          />
          <Stat
            icon={Database01Icon}
            label="Datasets"
            value={datasets.data?.length}
            to={`${base}/data`}
          />
          <Stat
            icon={WorkflowSquare10Icon}
            label="Job runs"
            value={runs.data?.total}
            to={`${base}/jobs`}
          />
          <Stat
            icon={CubeIcon}
            label="Models"
            value={models.data?.length}
            to={`${base}/models`}
          />
          <Stat
            icon={Rocket01Icon}
            label="Endpoints ready"
            value={deployments.data?.filter((d) => d.status === "ready").length}
            to={`${base}/serving`}
          />
        </div>

        <div className="grid gap-6 xl:grid-cols-[1fr_320px]">
          <Section
            title="Recent job runs"
            actions={
              <Link
                to={`${base}/jobs`}
                className="text-xs font-medium text-primary hover:underline"
              >
                View all
              </Link>
            }
          >
            {runs.isPending ? (
              <LoadingRows rows={4} />
            ) : runs.data && runs.data.items.length > 0 ? (
              <RunsTable slug={slug} runs={runs.data.items} />
            ) : (
              <EmptyBlock
                icon={WorkflowSquare10Icon}
                title="No jobs yet"
                description="Submit a training script from the Jobs page, the mb CLI or a CI pipeline."
              />
            )}
          </Section>

          <div className="flex flex-col gap-6">
            <Section title="Get started">
              <div className="flex flex-col overflow-hidden rounded-lg border bg-card">
                <Step
                  n={1}
                  to={`${base}/workspace?new=notebook`}
                  title="Explore in a notebook"
                  text="Attach to a notebook server and run cells."
                />
                <Step
                  n={2}
                  to={`${base}/data?upload=1`}
                  title="Version a dataset"
                  text="Uploads are stored DVC-compatible."
                />
                <Step
                  n={3}
                  to={`${base}/jobs?new=1`}
                  title="Run a training job"
                  text="Serverless or on your own machine."
                />
                <Step
                  n={4}
                  to={`${base}/models`}
                  title="Register and promote"
                  text={`Production needs ${project.gate_metric} ${project.gate_direction === "max" ? "≥" : "≤"} ${metric(project.gate_threshold)}.`}
                />
                <Step
                  n={5}
                  to={`${base}/serving?new=1`}
                  title="Deploy an endpoint"
                  text="Rolling updates and one-click rollback."
                />
              </div>
            </Section>

            <Section title="Compute today">
              <Card size="sm">
                <CardContent className="flex flex-col gap-4">
                  {compute.data ? (
                    <>
                      <Usage
                        label="Serverless jobs"
                        used={compute.data.usage.concurrent_runs}
                        limit={compute.data.quota.max_concurrent_runs}
                      />
                      <Usage
                        label="CPU hours"
                        used={compute.data.usage.cpu_hours_today}
                        limit={compute.data.quota.max_cpu_hours_per_day}
                      />
                      <div className="flex items-center justify-between text-xs">
                        <span className="text-muted-foreground">Machines</span>
                        <span className="flex items-center gap-3">
                          {compute.data.machines.length === 0 ? (
                            <span className="text-muted-foreground">None</span>
                          ) : (
                            compute.data.machines
                              .slice(0, 3)
                              .map((m) => (
                                <StatusDot
                                  key={m.id}
                                  status={m.status}
                                  label={m.name}
                                />
                              ))
                          )}
                        </span>
                      </div>
                    </>
                  ) : (
                    <LoadingRows rows={2} />
                  )}
                </CardContent>
              </Card>
            </Section>
          </div>
        </div>
      </PageBody>
    </>
  )
}

function Stat({
  icon,
  label,
  value,
  to,
}: {
  icon: IconSvgElement
  label: string
  value: number | undefined
  to: string
}) {
  return (
    <Link
      to={to}
      className="group rounded-xl outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
    >
      <Card size="sm" className="transition-colors group-hover:border-ring/50">
        <CardHeader>
          <CardDescription className="flex items-center gap-1.5">
            <Icon icon={icon} className="size-3.5" />
            {label}
          </CardDescription>
          <CardTitle className="text-2xl font-semibold tabular">
            {value ?? "—"}
          </CardTitle>
        </CardHeader>
      </Card>
    </Link>
  )
}

function Step({
  n,
  to,
  title,
  text,
}: {
  n: number
  to: string
  title: string
  text: ReactNode
}) {
  return (
    <Link
      to={to}
      className="group flex items-center gap-3 border-b px-3 py-2.5 last:border-b-0 hover:bg-muted/50"
    >
      <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-accent font-mono text-[11px] font-semibold text-accent-foreground">
        {n}
      </span>
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="font-medium">{title}</span>
        <span className="truncate text-xs text-muted-foreground">{text}</span>
      </span>
      <Icon
        icon={ArrowRight01Icon}
        className="size-3.5 text-muted-foreground transition-transform group-hover:translate-x-0.5"
      />
    </Link>
  )
}

function Usage({
  label,
  used,
  limit,
}: {
  label: string
  used: number
  limit: number
}) {
  const pct = Math.min(100, limit ? (used / limit) * 100 : 0)
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-center justify-between text-xs">
        <span className="flex items-center gap-1.5 text-muted-foreground">
          <Icon icon={CpuIcon} className="size-3.5" />
          {label}
        </span>
        <span className="tabular">
          {metric(Math.round(used * 100) / 100)}{" "}
          <span className="text-muted-foreground">/ {metric(limit)}</span>
        </span>
      </div>
      <Progress value={pct} />
    </div>
  )
}
