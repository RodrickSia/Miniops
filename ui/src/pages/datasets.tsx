import { useQuery } from "@tanstack/react-query"
import { lazy, Suspense, useState } from "react"
import { Link, useSearchParams } from "react-router"
import { Database01Icon, Upload04Icon } from "@hugeicons/core-free-icons"

import { Icon } from "@/components/app/icon"
import { PageBody, PageHeader } from "@/components/app/page"
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/app/states"
import { UploadDialog } from "@/components/app/upload-dialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { bytes, plural, timeAgo } from "@/lib/format"
import { useProject } from "@/lib/project"
import { queries } from "@/lib/queries"

const LineageGraph = lazy(() =>
  import("@/components/app/lineage-graph").then((m) => ({
    default: m.LineageGraph,
  }))
)

export default function DatasetsPage() {
  const { slug } = useProject()
  const [params, setParams] = useSearchParams()
  const datasets = useQuery(queries.datasets(slug))
  const [uploadOpen, setUploadOpen] = useState(params.get("upload") === "1")
  const tab = params.get("tab") ?? "datasets"

  return (
    <>
      <PageHeader
        title="Data"
        description="Versioned datasets, stored in a DVC-compatible layout. Each upload with new content becomes a new version."
        actions={
          <Button onClick={() => setUploadOpen(true)}>
            <Icon icon={Upload04Icon} data-icon="inline-start" />
            Upload data
          </Button>
        }
      />
      <PageBody>
        <Tabs
          value={tab}
          onValueChange={(value) =>
            setParams({ tab: value }, { replace: true })
          }
        >
          <TabsList>
            <TabsTrigger value="datasets">Datasets</TabsTrigger>
            <TabsTrigger value="lineage">Lineage</TabsTrigger>
          </TabsList>
          <TabsContent value="datasets" className="pt-3">
            {datasets.isPending ? (
              <LoadingRows rows={4} />
            ) : datasets.error ? (
              <ErrorBlock error={datasets.error} />
            ) : datasets.data.length === 0 ? (
              <EmptyBlock
                icon={Database01Icon}
                title="No datasets yet"
                description="Upload a CSV, Parquet or any file. Jobs can then train on a specific version."
              >
                <Button onClick={() => setUploadOpen(true)}>Upload data</Button>
              </EmptyBlock>
            ) : (
              <div className="overflow-hidden rounded-lg border bg-card">
                <Table>
                  <TableHeader>
                    <TableRow className="bg-muted/40 hover:bg-muted/40">
                      <TableHead>Dataset</TableHead>
                      <TableHead>Latest</TableHead>
                      <TableHead>File</TableHead>
                      <TableHead className="text-right">Size</TableHead>
                      <TableHead>Updated</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {datasets.data.map((ds) => (
                      <TableRow key={ds.id} className="group">
                        <TableCell>
                          <Link
                            to={`/p/${slug}/data/${ds.name}`}
                            className="flex flex-col"
                          >
                            <span className="flex items-center gap-2 font-medium group-hover:text-primary">
                              <Icon
                                icon={Database01Icon}
                                className="size-4 text-muted-foreground"
                              />
                              {ds.name}
                            </span>
                            {ds.description ? (
                              <span className="pl-6 text-xs text-muted-foreground">
                                {ds.description}
                              </span>
                            ) : null}
                          </Link>
                        </TableCell>
                        <TableCell>
                          <Badge variant="secondary" className="font-mono">
                            v{ds.latest?.version ?? 0}
                          </Badge>
                          <span className="ml-2 text-xs text-muted-foreground">
                            {plural(ds.version_count, "version")}
                          </span>
                        </TableCell>
                        <TableCell className="font-mono text-xs text-muted-foreground">
                          {ds.latest?.filename ?? "—"}
                        </TableCell>
                        <TableCell className="text-right text-muted-foreground tabular">
                          {bytes(ds.latest?.size_bytes)}
                        </TableCell>
                        <TableCell className="text-muted-foreground">
                          {timeAgo(ds.latest?.created_at ?? ds.created_at)}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            )}
          </TabsContent>
          <TabsContent value="lineage" className="pt-3">
            <ProjectLineage slug={slug} />
          </TabsContent>
        </Tabs>
      </PageBody>
      <UploadDialog
        slug={slug}
        open={uploadOpen}
        onOpenChange={setUploadOpen}
      />
    </>
  )
}

function ProjectLineage({ slug }: { slug: string }) {
  const lineage = useQuery(queries.lineage(slug))
  if (lineage.isPending) return <Skeleton className="h-96 w-full" />
  if (lineage.error) return <ErrorBlock error={lineage.error} />
  if (lineage.data.nodes.length === 0) {
    return (
      <EmptyBlock
        icon={Database01Icon}
        title="Nothing to trace yet"
        description="Lineage appears once a job trains on a dataset version."
      />
    )
  }
  return (
    <Suspense fallback={<Skeleton className="h-96 w-full" />}>
      <LineageGraph slug={slug} lineage={lineage.data} className="h-[32rem]" />
    </Suspense>
  )
}
