import { Link } from "react-router"

import { StatusDot } from "@/components/app/status"
import { Badge } from "@/components/ui/badge"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { duration, shortId, timeAgo } from "@/lib/format"
import type { Run } from "@/lib/types"

export function computeLabel(run: Pick<Run, "compute_type" | "size">) {
  return run.compute_type === "serverless"
    ? `Serverless · ${run.size}`
    : `Machine · ${run.size}`
}

export function RunsTable({
  slug,
  runs,
  showKind = false,
}: {
  slug: string
  runs: Run[]
  showKind?: boolean
}) {
  return (
    <div className="overflow-hidden rounded-lg border bg-card">
      <Table>
        <TableHeader>
          <TableRow className="bg-muted/40 hover:bg-muted/40">
            <TableHead>Run</TableHead>
            {showKind ? <TableHead>Type</TableHead> : null}
            <TableHead>Status</TableHead>
            <TableHead>Compute</TableHead>
            <TableHead>Started</TableHead>
            <TableHead className="text-right">Duration</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {runs.map((run) => (
            <TableRow key={run.id} className="group">
              <TableCell className="max-w-72">
                <Link
                  to={`/p/${slug}/runs/${run.id}`}
                  className="flex flex-col outline-none"
                >
                  <span className="truncate font-medium group-hover:text-primary">
                    {run.name}
                  </span>
                  <span className="font-mono text-[11px] text-muted-foreground">
                    {shortId(run.id)}
                  </span>
                </Link>
              </TableCell>
              {showKind ? (
                <TableCell>
                  <Badge variant="outline" className="capitalize">
                    {run.kind}
                  </Badge>
                </TableCell>
              ) : null}
              <TableCell>
                <div className="flex flex-col gap-0.5">
                  <StatusDot status={run.status} />
                  {run.message && run.status !== "succeeded" ? (
                    <span
                      className="max-w-64 truncate text-[11px] text-muted-foreground"
                      title={run.message}
                    >
                      {run.message}
                    </span>
                  ) : null}
                </div>
              </TableCell>
              <TableCell className="text-muted-foreground">
                {computeLabel(run)}
              </TableCell>
              <TableCell className="text-muted-foreground">
                {timeAgo(run.started_at ?? run.created_at)}
              </TableCell>
              <TableCell className="text-right text-muted-foreground tabular">
                {run.started_at
                  ? duration(run.started_at, run.finished_at)
                  : "—"}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}
