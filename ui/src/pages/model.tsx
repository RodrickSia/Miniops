import { useMutation, useQuery } from "@tanstack/react-query"
import { useState, type FormEvent } from "react"
import { Link, useNavigate, useParams } from "react-router"
import { toast } from "sonner"
import {
  ArrowDown01Icon,
  Award01Icon,
  CancelCircleIcon,
  CheckmarkCircle02Icon,
  CubeIcon,
  Rocket01Icon,
  Tag01Icon,
} from "@hugeicons/core-free-icons"

import { Icon } from "@/components/app/icon"
import { PageBody, PageHeader, Section } from "@/components/app/page"
import { ErrorBlock, LoadingRows } from "@/components/app/states"
import { StatusDot } from "@/components/app/status"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
} from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { ApiError, api, p } from "@/lib/api"
import { formatDate, metric, plural, timeAgo } from "@/lib/format"
import { useProject } from "@/lib/project"
import { queries } from "@/lib/queries"
import { qk, queryClient } from "@/lib/query"
import type { ModelDetail, ModelVersion } from "@/lib/types"
import { cn } from "@/lib/utils"

function gateResult(version: ModelVersion, gate: ModelDetail["gate"]) {
  const value = version.metrics[gate.metric]
  if (value === undefined) return { value: null, passes: false }
  return {
    value,
    passes:
      gate.direction === "max"
        ? value >= gate.threshold
        : value <= gate.threshold,
  }
}

export default function ModelPage() {
  const { name = "" } = useParams()
  const { slug } = useProject()
  const navigate = useNavigate()
  const model = useQuery(queries.model(slug, name))
  const [customFor, setCustomFor] = useState<ModelVersion | null>(null)

  const promote = useMutation({
    mutationFn: ({ version, alias }: { version: string; alias: string }) =>
      api.post(p(slug, `/models/${name}/versions/${version}/promote`), {
        alias,
      }),
    onSuccess: (_, { version, alias }) =>
      toast.success(`Version ${version} is now ${alias}.`),
    onError: (error) => {
      if (error instanceof ApiError && error.status === 409)
        toast.error(error.message, { duration: 8000 })
      else toast.error(error.message)
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: qk.model(slug, name) })
      void queryClient.invalidateQueries({ queryKey: qk.models(slug) })
    },
  })

  if (model.isPending) {
    return (
      <div className="p-6">
        <LoadingRows rows={6} />
      </div>
    )
  }
  if (model.error) {
    return (
      <div className="p-6">
        <ErrorBlock error={model.error} title="Model not found" />
      </div>
    )
  }
  const m = model.data
  const gate = m.gate
  const versions = m.versions.toSorted(
    (a, b) => Number(b.version) - Number(a.version)
  )
  const metricKeys = [
    ...new Set(versions.flatMap((v) => Object.keys(v.metrics))),
  ]
    .filter((k) => k !== gate.metric)
    .slice(0, 3)
  const gateText = `${gate.metric} ${gate.direction === "max" ? "≥" : "≤"} ${metric(gate.threshold)}`

  return (
    <>
      <PageHeader
        crumbs={[
          { label: "Models", to: `/p/${slug}/models` },
          { label: m.name },
        ]}
        title={
          <span className="flex items-center gap-2">
            <Icon icon={CubeIcon} className="size-5 text-muted-foreground" />
            {m.name}
          </span>
        }
        description={<span className="font-mono text-xs">{m.full_name}</span>}
        actions={
          <Button
            onClick={() => navigate(`/p/${slug}/serving?new=1&model=${m.name}`)}
          >
            <Icon icon={Rocket01Icon} data-icon="inline-start" />
            Deploy
          </Button>
        }
        meta={
          <>
            <span className="flex items-center gap-1.5">
              <Icon icon={Award01Icon} className="size-3.5" />
              Production gate:{" "}
              <span className="font-medium text-foreground">{gateText}</span>
            </span>
            <span>{plural(versions.length, "version")}</span>
          </>
        }
      />
      <PageBody>
        <Section title="Versions">
          <div className="scrollbar-thin overflow-x-auto rounded-lg border bg-card">
            <Table>
              <TableHeader>
                <TableRow className="bg-muted/40 hover:bg-muted/40">
                  <TableHead>Version</TableHead>
                  <TableHead>Aliases</TableHead>
                  <TableHead className="text-right">
                    <span className="font-mono text-[11px] text-primary">
                      {gate.metric}
                    </span>
                  </TableHead>
                  {metricKeys.map((k) => (
                    <TableHead key={k} className="text-right">
                      <span className="font-mono text-[11px]">{k}</span>
                    </TableHead>
                  ))}
                  <TableHead>Trained by</TableHead>
                  <TableHead>Registered</TableHead>
                  <TableHead className="w-28">
                    <span className="sr-only">Actions</span>
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {versions.map((version) => {
                  const result = gateResult(version, gate)
                  const jobRun = version.tags["mb.run_id"]
                  return (
                    <TableRow key={version.version}>
                      <TableCell className="font-mono text-xs font-semibold">
                        v{version.version}
                      </TableCell>
                      <TableCell>
                        <div className="flex flex-wrap gap-1">
                          {version.aliases.map((alias) => (
                            <Badge
                              key={alias}
                              variant={
                                alias === "production" ? "default" : "secondary"
                              }
                              className="font-normal"
                            >
                              {alias}
                            </Badge>
                          ))}
                        </div>
                      </TableCell>
                      <TableCell className="text-right">
                        <span
                          className={cn(
                            "inline-flex items-center gap-1 font-mono text-xs tabular",
                            result.value === null
                              ? "text-muted-foreground"
                              : result.passes
                                ? "text-success"
                                : "text-destructive"
                          )}
                        >
                          {result.value === null
                            ? "not logged"
                            : metric(result.value)}
                          {result.value === null ? null : (
                            <Icon
                              icon={
                                result.passes
                                  ? CheckmarkCircle02Icon
                                  : CancelCircleIcon
                              }
                              className="size-3.5"
                            />
                          )}
                        </span>
                      </TableCell>
                      {metricKeys.map((k) => (
                        <TableCell
                          key={k}
                          className="text-right font-mono text-xs text-muted-foreground tabular"
                        >
                          {metric(version.metrics[k])}
                        </TableCell>
                      ))}
                      <TableCell>
                        {jobRun ? (
                          <Link
                            to={`/p/${slug}/runs/${jobRun}`}
                            className="text-xs text-primary hover:underline"
                          >
                            Job run
                          </Link>
                        ) : version.run_id ? (
                          <Link
                            to={`/p/${slug}/experiments?run=${version.run_id}`}
                            className="text-xs text-primary hover:underline"
                          >
                            MLflow run
                          </Link>
                        ) : (
                          <span className="text-xs text-muted-foreground">
                            —
                          </span>
                        )}
                        {version.tags["mb.git_commit"] ? (
                          <span className="ml-2 font-mono text-[11px] text-muted-foreground">
                            {version.tags["mb.git_commit"].slice(0, 7)}
                          </span>
                        ) : null}
                      </TableCell>
                      <TableCell className="text-muted-foreground">
                        {timeAgo(version.created_at)}
                      </TableCell>
                      <TableCell>
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button
                              variant="outline"
                              size="sm"
                              disabled={promote.isPending}
                            >
                              Promote
                              <Icon
                                icon={ArrowDown01Icon}
                                data-icon="inline-end"
                              />
                            </Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end" className="w-60">
                            <DropdownMenuLabel>
                              Point an alias at v{version.version}
                            </DropdownMenuLabel>
                            <DropdownMenuGroup>
                              <DropdownMenuItem
                                onSelect={() =>
                                  promote.mutate({
                                    version: version.version,
                                    alias: "staging",
                                  })
                                }
                              >
                                <Icon icon={Tag01Icon} />
                                staging
                              </DropdownMenuItem>
                              <DropdownMenuItem
                                onSelect={() =>
                                  promote.mutate({
                                    version: version.version,
                                    alias: "production",
                                  })
                                }
                              >
                                <Icon icon={Award01Icon} />
                                <span className="flex flex-1 flex-col">
                                  production
                                  <span className="text-[11px] text-muted-foreground">
                                    Needs {gateText}
                                  </span>
                                </span>
                              </DropdownMenuItem>
                            </DropdownMenuGroup>
                            <DropdownMenuSeparator />
                            <DropdownMenuGroup>
                              <DropdownMenuItem
                                onSelect={() => setCustomFor(version)}
                              >
                                Another alias…
                              </DropdownMenuItem>
                              <DropdownMenuItem
                                onSelect={() =>
                                  navigate(
                                    `/p/${slug}/serving?new=1&model=${m.name}&version=${version.version}`
                                  )
                                }
                              >
                                <Icon icon={Rocket01Icon} />
                                Deploy this version
                              </DropdownMenuItem>
                            </DropdownMenuGroup>
                          </DropdownMenuContent>
                        </DropdownMenu>
                      </TableCell>
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          </div>
        </Section>

        <div className="grid gap-6 xl:grid-cols-[1fr_22rem]">
          <Section
            title="Promotion history"
            description="Every attempt is recorded, including the ones the gate blocked."
          >
            {m.promotions.length === 0 ? (
              <p className="text-[13px] text-muted-foreground">
                No promotions yet.
              </p>
            ) : (
              <div className="overflow-hidden rounded-lg border bg-card">
                <Table>
                  <TableHeader>
                    <TableRow className="bg-muted/40 hover:bg-muted/40">
                      <TableHead>When</TableHead>
                      <TableHead>Change</TableHead>
                      <TableHead>Result</TableHead>
                      <TableHead>By</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {m.promotions.map((promotion) => (
                      <TableRow key={promotion.id}>
                        <TableCell
                          className="text-muted-foreground"
                          title={formatDate(promotion.created_at)}
                        >
                          {timeAgo(promotion.created_at)}
                        </TableCell>
                        <TableCell>
                          <span className="font-mono text-xs">
                            v{promotion.version}
                          </span>{" "}
                          →{" "}
                          <span className="font-medium">{promotion.alias}</span>
                        </TableCell>
                        <TableCell className="max-w-96">
                          <div className="flex flex-col gap-0.5">
                            <StatusDot
                              status={promotion.passed ? "succeeded" : "failed"}
                              label={promotion.passed ? "Promoted" : "Blocked"}
                            />
                            <span className="text-[11px] text-muted-foreground">
                              {promotion.reason}
                            </span>
                          </div>
                        </TableCell>
                        <TableCell className="text-muted-foreground">
                          {promotion.promoted_by_name ?? "—"}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            )}
          </Section>
          <Section title="Endpoints">
            {m.deployments.length === 0 ? (
              <p className="text-[13px] text-muted-foreground">
                This model is not deployed.
              </p>
            ) : (
              <div className="flex flex-col divide-y rounded-lg border bg-card">
                {m.deployments.map((d) => (
                  <Link
                    key={d.name}
                    to={`/p/${slug}/serving/${d.name}`}
                    className="flex items-center justify-between px-3 py-2.5 hover:bg-muted/50"
                  >
                    <span className="flex flex-col">
                      <span className="font-medium">{d.name}</span>
                      <span className="font-mono text-[11px] text-muted-foreground">
                        v{d.version}
                      </span>
                    </span>
                    <StatusDot status={d.status} />
                  </Link>
                ))}
              </div>
            )}
          </Section>
        </div>
      </PageBody>
      <AliasDialog
        version={customFor}
        onClose={() => setCustomFor(null)}
        onSubmit={(alias) => {
          if (customFor) promote.mutate({ version: customFor.version, alias })
          setCustomFor(null)
        }}
      />
    </>
  )
}

function AliasDialog({
  version,
  onClose,
  onSubmit,
}: {
  version: ModelVersion | null
  onClose: () => void
  onSubmit: (alias: string) => void
}) {
  const [alias, setAlias] = useState("")
  const submit = (event: FormEvent) => {
    event.preventDefault()
    onSubmit(alias)
    setAlias("")
  }
  return (
    <Dialog
      open={version !== null}
      onOpenChange={(open) => (open ? undefined : onClose())}
    >
      <DialogContent className="sm:max-w-sm">
        <form onSubmit={submit} className="flex flex-col gap-5">
          <DialogHeader>
            <DialogTitle>Set an alias on v{version?.version}</DialogTitle>
            <DialogDescription>
              Aliases are stable names that deployments and code can refer to.
            </DialogDescription>
          </DialogHeader>
          <FieldGroup>
            <Field>
              <FieldLabel htmlFor="alias">Alias</FieldLabel>
              <Input
                id="alias"
                required
                pattern="[a-z][a-z0-9_-]{0,31}"
                placeholder="challenger"
                value={alias}
                onChange={(e) => setAlias(e.target.value.toLowerCase())}
              />
              <FieldDescription>Only production is gated.</FieldDescription>
            </Field>
          </FieldGroup>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit">Set alias</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
