import { useQuery } from "@tanstack/react-query"
import { lazy, Suspense, useState } from "react"
import { useParams, useSearchParams } from "react-router"
import { toast } from "sonner"
import {
  Database01Icon,
  Download04Icon,
  Upload04Icon,
} from "@hugeicons/core-free-icons"

import { CodeBlock, Mono } from "@/components/app/copy"
import { Icon } from "@/components/app/icon"
import { PageHeader } from "@/components/app/page"
import { RunsTable } from "@/components/app/runs-table"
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
import { api, p } from "@/lib/api"
import { bytes, formatDate, plural, timeAgo } from "@/lib/format"
import { useProject } from "@/lib/project"
import { queries } from "@/lib/queries"
import type { DatasetVersion, Run } from "@/lib/types"
import { cn } from "@/lib/utils"

const LineageGraph = lazy(() =>
  import("@/components/app/lineage-graph").then((m) => ({
    default: m.LineageGraph,
  }))
)

export default function DatasetPage() {
  const { name = "" } = useParams()
  const { slug } = useProject()
  const [params, setParams] = useSearchParams()
  const dataset = useQuery(queries.dataset(slug, name))
  const [uploadOpen, setUploadOpen] = useState(false)

  if (dataset.isPending) {
    return (
      <div className="p-6">
        <LoadingRows rows={6} />
      </div>
    )
  }
  if (dataset.error) {
    return (
      <div className="p-6">
        <ErrorBlock error={dataset.error} title="Dataset not found" />
      </div>
    )
  }
  const versions = dataset.data.versions.toSorted(
    (a, b) => b.version - a.version
  )
  const requested = Number(params.get("version"))
  const current = versions.find((v) => v.version === requested) ?? versions[0]

  const download = async (version: DatasetVersion) => {
    try {
      const { url } = await api.get<{ url: string }>(
        p(slug, `/datasets/${name}/versions/${version.version}/download`)
      )
      window.location.assign(url)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Download failed")
    }
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[{ label: "Data", to: `/p/${slug}/data` }, { label: name }]}
        title={
          <span className="flex items-center gap-2">
            <Icon
              icon={Database01Icon}
              className="size-5 text-muted-foreground"
            />
            {name}
          </span>
        }
        description={dataset.data.description || undefined}
        actions={
          <>
            {current ? (
              <Button variant="outline" onClick={() => void download(current)}>
                <Icon icon={Download04Icon} data-icon="inline-start" />
                Download v{current.version}
              </Button>
            ) : null}
            <Button onClick={() => setUploadOpen(true)}>
              <Icon icon={Upload04Icon} data-icon="inline-start" />
              New version
            </Button>
          </>
        }
        meta={
          <>
            <span>{plural(versions.length, "version")}</span>
            <span>Created {timeAgo(dataset.data.created_at)}</span>
          </>
        }
      />
      <div className="grid min-h-0 flex-1 lg:grid-cols-[17rem_1fr]">
        <aside
          className="scrollbar-thin overflow-y-auto border-r bg-surface p-3"
          aria-label="Versions"
        >
          <h2 className="px-2 pb-2 text-xs font-medium text-muted-foreground">
            Versions
          </h2>
          <ol className="flex flex-col gap-0.5">
            {versions.map((v) => (
              <li key={v.id}>
                <button
                  type="button"
                  onClick={() =>
                    setParams({ version: String(v.version) }, { replace: true })
                  }
                  className={cn(
                    "flex w-full flex-col gap-0.5 rounded-md px-2 py-1.5 text-left transition-colors hover:bg-muted",
                    v.id === current?.id &&
                      "bg-accent text-accent-foreground hover:bg-accent"
                  )}
                >
                  <span className="flex items-center justify-between gap-2">
                    <span className="font-mono text-xs font-semibold">
                      v{v.version}
                    </span>
                    <span className="text-[11px] text-muted-foreground">
                      {timeAgo(v.created_at)}
                    </span>
                  </span>
                  <span className="truncate text-xs text-muted-foreground">
                    {v.message || v.filename}
                  </span>
                </button>
              </li>
            ))}
          </ol>
        </aside>
        <section className="min-w-0 scrollbar-thin overflow-y-auto px-6 py-5">
          {current ? (
            <VersionView slug={slug} name={name} version={current} />
          ) : (
            <EmptyBlock icon={Database01Icon} title="No versions" />
          )}
        </section>
      </div>
      <UploadDialog
        slug={slug}
        open={uploadOpen}
        onOpenChange={setUploadOpen}
        dataset={{ name, description: dataset.data.description }}
      />
    </div>
  )
}

function VersionView({
  slug,
  name,
  version,
}: {
  slug: string
  name: string
  version: DatasetVersion
}) {
  const detail = useQuery({
    queryKey: ["datasetVersion", slug, name, version.version],
    queryFn: () =>
      api.get<{ dvc_file: string; dvc_remote: string; runs: Run[] }>(
        p(slug, `/datasets/${name}/versions/${version.version}`)
      ),
  })
  const columns = version.schema_info.columns ?? []
  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-[13px]">
        <span className="flex items-center gap-2">
          <Badge variant="secondary" className="font-mono">
            v{version.version}
          </Badge>
          <span className="font-mono text-xs">{version.filename}</span>
        </span>
        <Stat label="Size" value={bytes(version.size_bytes)} />
        <Stat label="Format" value={version.schema_info.format ?? "file"} />
        {columns.length ? (
          <Stat label="Columns" value={String(columns.length)} />
        ) : null}
        <Stat label="Uploaded" value={formatDate(version.created_at)} />
        <span className="flex items-center gap-1.5 text-xs">
          <span className="text-muted-foreground">MD5</span>
          <Mono>{version.md5}</Mono>
        </span>
      </div>
      {version.message ? (
        <p className="text-[13px] text-muted-foreground">{version.message}</p>
      ) : null}
      <Tabs defaultValue="preview">
        <TabsList>
          <TabsTrigger value="preview">Preview</TabsTrigger>
          <TabsTrigger value="schema">Schema</TabsTrigger>
          <TabsTrigger value="usage">Used by</TabsTrigger>
          <TabsTrigger value="lineage">Lineage</TabsTrigger>
          <TabsTrigger value="dvc">DVC</TabsTrigger>
        </TabsList>
        <TabsContent value="preview" className="pt-3">
          <Preview slug={slug} name={name} version={version.version} />
        </TabsContent>
        <TabsContent value="schema" className="pt-3">
          {columns.length ? (
            <div className="max-w-xl overflow-hidden rounded-lg border bg-card">
              <Table>
                <TableHeader>
                  <TableRow className="bg-muted/40 hover:bg-muted/40">
                    <TableHead>Column</TableHead>
                    <TableHead>Type</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {columns.map((col) => (
                    <TableRow key={col.name}>
                      <TableCell className="font-mono text-xs">
                        {col.name}
                      </TableCell>
                      <TableCell className="font-mono text-xs text-muted-foreground">
                        {col.type}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          ) : (
            <p className="text-[13px] text-muted-foreground">
              The schema is detected for CSV, TSV and Parquet files.
            </p>
          )}
        </TabsContent>
        <TabsContent value="usage" className="pt-3">
          {detail.isPending ? (
            <LoadingRows rows={3} />
          ) : detail.data && detail.data.runs.length > 0 ? (
            <RunsTable slug={slug} runs={detail.data.runs} />
          ) : (
            <p className="text-[13px] text-muted-foreground">
              No job has trained on this version yet.
            </p>
          )}
        </TabsContent>
        <TabsContent value="lineage" className="pt-3">
          <VersionLineage slug={slug} name={name} version={version} />
        </TabsContent>
        <TabsContent value="dvc" className="flex max-w-3xl flex-col gap-4 pt-3">
          <p className="text-[13px] text-muted-foreground">
            The file is stored at its DVC cache path, so the DVC command line
            can fetch this exact version. Save the pointer as{" "}
            <code className="font-mono text-xs">{version.filename}.dvc</code> in
            your repository, then:
          </p>
          {detail.data ? (
            <>
              <CodeBlock code={detail.data.dvc_file} />
              <CodeBlock
                code={`dvc remote add -d minibricks ${detail.data.dvc_remote}\ndvc pull ${version.filename}.dvc`}
              />
            </>
          ) : (
            <Skeleton className="h-24 w-full" />
          )}
        </TabsContent>
      </Tabs>
    </div>
  )
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <span className="flex items-center gap-1.5 text-xs">
      <span className="text-muted-foreground">{label}</span>
      <span>{value}</span>
    </span>
  )
}

function Preview({
  slug,
  name,
  version,
}: {
  slug: string
  name: string
  version: number
}) {
  const preview = useQuery({
    queryKey: ["datasetPreview", slug, name, version],
    queryFn: () =>
      api.get<{ columns: string[]; rows: string[][]; supported: boolean }>(
        p(slug, `/datasets/${name}/versions/${version}/preview?rows=50`)
      ),
    staleTime: Infinity,
  })
  if (preview.isPending) return <LoadingRows rows={5} />
  if (preview.error) return <ErrorBlock error={preview.error} />
  if (!preview.data.supported)
    return (
      <p className="text-[13px] text-muted-foreground">
        Previews are available for CSV and TSV files.
      </p>
    )
  return (
    <div className="max-h-[32rem] scrollbar-thin overflow-auto rounded-lg border bg-card">
      <table className="w-full border-collapse text-xs">
        <thead className="sticky top-0 bg-muted">
          <tr>
            <th className="border-b px-2 py-1.5 text-right font-normal text-muted-foreground">
              {" "}
            </th>
            {preview.data.columns.map((col, i) => (
              <th
                key={`${col}-${i}`}
                className="border-b px-3 py-1.5 text-left font-mono font-medium whitespace-nowrap"
              >
                {col}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {preview.data.rows.map((row, r) => (
            <tr key={r} className="hover:bg-muted/50">
              <td className="border-b px-2 py-1 text-right text-muted-foreground tabular">
                {r + 1}
              </td>
              {row.map((cell, c) => (
                <td
                  key={c}
                  className="max-w-64 truncate border-b px-3 py-1 font-mono whitespace-nowrap tabular"
                >
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function VersionLineage({
  slug,
  name,
  version,
}: {
  slug: string
  name: string
  version: DatasetVersion
}) {
  const lineage = useQuery(queries.lineage(slug, name, version.version))
  if (lineage.isPending) return <Skeleton className="h-96 w-full" />
  if (lineage.error) return <ErrorBlock error={lineage.error} />
  if (lineage.data.nodes.length <= 1) {
    return (
      <p className="text-[13px] text-muted-foreground">
        Nothing has been built from this version yet.
      </p>
    )
  }
  return (
    <Suspense fallback={<Skeleton className="h-96 w-full" />}>
      <LineageGraph
        slug={slug}
        lineage={lineage.data}
        focusId={`data:${version.id}`}
      />
    </Suspense>
  )
}
