import { useQuery } from "@tanstack/react-query"
import { Link } from "react-router"
import { CubeIcon } from "@hugeicons/core-free-icons"

import { Icon } from "@/components/app/icon"
import { PageBody, PageHeader } from "@/components/app/page"
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/app/states"
import { Badge } from "@/components/ui/badge"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { metric, timeAgo } from "@/lib/format"
import { useProject } from "@/lib/project"
import { queries } from "@/lib/queries"

export default function ModelsPage() {
  const project = useProject()
  const slug = project.slug
  const models = useQuery(queries.models(slug))
  const deployments = useQuery(queries.deployments(slug))
  return (
    <>
      <PageHeader
        title="Models"
        description={
          <>
            Registered model versions and their aliases. Moving the{" "}
            <span className="font-medium text-foreground">production</span>{" "}
            alias requires {project.gate_metric}{" "}
            {project.gate_direction === "max" ? "≥" : "≤"}{" "}
            {metric(project.gate_threshold)}.
          </>
        }
      />
      <PageBody>
        {models.isPending ? (
          <LoadingRows rows={4} />
        ) : models.error ? (
          <ErrorBlock
            error={models.error}
            title="The model registry is not reachable"
          />
        ) : models.data.length === 0 ? (
          <EmptyBlock
            icon={CubeIcon}
            title="No registered models"
            description="Register a model from a finished run on its experiment page, or with mb model register in CI."
          />
        ) : (
          <div className="overflow-hidden rounded-lg border bg-card">
            <Table>
              <TableHeader>
                <TableRow className="bg-muted/40 hover:bg-muted/40">
                  <TableHead>Model</TableHead>
                  <TableHead>Latest version</TableHead>
                  <TableHead>Aliases</TableHead>
                  <TableHead>Endpoints</TableHead>
                  <TableHead>Updated</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {models.data.map((model) => {
                  const endpoints = (deployments.data ?? []).filter(
                    (d) => d.model_name === model.name
                  )
                  return (
                    <TableRow key={model.full_name} className="group">
                      <TableCell>
                        <Link
                          to={`/p/${slug}/models/${model.name}`}
                          className="flex flex-col"
                        >
                          <span className="flex items-center gap-2 font-medium group-hover:text-primary">
                            <Icon
                              icon={CubeIcon}
                              className="size-4 text-muted-foreground"
                            />
                            {model.name}
                          </span>
                          <span className="pl-6 font-mono text-[11px] text-muted-foreground">
                            {model.full_name}
                          </span>
                        </Link>
                      </TableCell>
                      <TableCell className="font-mono text-xs">
                        {model.latest_version
                          ? `v${model.latest_version}`
                          : "—"}
                      </TableCell>
                      <TableCell>
                        <div className="flex flex-wrap gap-1">
                          {Object.entries(model.aliases).length === 0 ? (
                            <span className="text-xs text-muted-foreground">
                              None
                            </span>
                          ) : (
                            Object.entries(model.aliases).map(
                              ([alias, version]) => (
                                <Badge
                                  key={alias}
                                  variant={
                                    alias === "production"
                                      ? "default"
                                      : "secondary"
                                  }
                                  className="font-normal"
                                >
                                  {alias} · v{version}
                                </Badge>
                              )
                            )
                          )}
                        </div>
                      </TableCell>
                      <TableCell className="text-muted-foreground">
                        {endpoints.length
                          ? endpoints.map((d) => d.name).join(", ")
                          : "—"}
                      </TableCell>
                      <TableCell className="text-muted-foreground">
                        {timeAgo(model.last_updated)}
                      </TableCell>
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          </div>
        )}
      </PageBody>
    </>
  )
}
