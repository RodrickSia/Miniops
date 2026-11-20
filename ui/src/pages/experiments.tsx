import { useQuery } from "@tanstack/react-query"
import { Link, Navigate, useSearchParams } from "react-router"
import { LinkSquare02Icon, TestTube01Icon } from "@hugeicons/core-free-icons"

import { Icon } from "@/components/app/icon"
import { PageBody, PageHeader } from "@/components/app/page"
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/app/states"
import { Button } from "@/components/ui/button"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { timeAgo } from "@/lib/format"
import { useProject } from "@/lib/project"
import { queries } from "@/lib/queries"

export default function ExperimentsPage() {
  const { slug } = useProject()
  const [params] = useSearchParams()
  const runParam = params.get("run")
  const experiments = useQuery(queries.experiments(slug))
  const mlflowRun = useQuery({
    ...queries.mlflowRun(slug, runParam ?? ""),
    enabled: Boolean(runParam),
  })

  if (runParam && mlflowRun.data) {
    return (
      <Navigate
        to={`/p/${slug}/experiments/${mlflowRun.data.experiment_id}?run=${runParam}`}
        replace
      />
    )
  }
  const list = (experiments.data?.experiments ?? []).toSorted(
    (a, b) => (b.last_update_time ?? 0) - (a.last_update_time ?? 0)
  )
  return (
    <>
      <PageHeader
        title="Experiments"
        description="Every training run logs parameters, metrics and models to MLflow. Experiments group the runs of one task."
        actions={
          experiments.data?.mlflow_ui ? (
            <Button variant="outline" asChild>
              <a
                href={experiments.data.mlflow_ui}
                target="_blank"
                rel="noreferrer"
              >
                <Icon icon={LinkSquare02Icon} data-icon="inline-start" />
                Open MLflow
              </a>
            </Button>
          ) : null
        }
      />
      <PageBody>
        {experiments.isPending || (runParam && mlflowRun.isPending) ? (
          <LoadingRows rows={4} />
        ) : experiments.error ? (
          <ErrorBlock
            error={experiments.error}
            title="The experiment tracker is not reachable"
          />
        ) : list.length === 0 ? (
          <EmptyBlock
            icon={TestTube01Icon}
            title="No experiments yet"
            description="Run a job or a notebook that calls mlflow.start_run(). Experiments are created for you."
          />
        ) : (
          <div className="overflow-hidden rounded-lg border bg-card">
            <Table>
              <TableHeader>
                <TableRow className="bg-muted/40 hover:bg-muted/40">
                  <TableHead>Experiment</TableHead>
                  <TableHead>MLflow path</TableHead>
                  <TableHead>Last updated</TableHead>
                  <TableHead>Created</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {list.map((exp) => (
                  <TableRow key={exp.id} className="group">
                    <TableCell>
                      <Link
                        to={`/p/${slug}/experiments/${exp.id}`}
                        className="flex items-center gap-2 font-medium group-hover:text-primary"
                      >
                        <Icon
                          icon={TestTube01Icon}
                          className="size-4 text-muted-foreground"
                        />
                        {exp.name}
                      </Link>
                    </TableCell>
                    <TableCell className="font-mono text-xs text-muted-foreground">
                      {exp.path}
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {timeAgo(exp.last_update_time)}
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {timeAgo(exp.creation_time)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </PageBody>
    </>
  )
}
