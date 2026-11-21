import { useMutation, useQuery } from "@tanstack/react-query"
import { useState, type FormEvent } from "react"
import { Link, useNavigate, useParams } from "react-router"
import { toast } from "sonner"
import {
  ArrowTurnBackwardIcon,
  Delete02Icon,
  Key01Icon,
  MoreHorizontalIcon,
  PlayIcon,
  Rocket01Icon,
  SentIcon,
  StopCircleIcon,
} from "@hugeicons/core-free-icons"

import { ApiKeyDialog } from "@/components/app/api-key-dialog"
import { CodeBlock, CopyButton } from "@/components/app/copy"
import { Icon } from "@/components/app/icon"
import { PageBody, PageHeader, Section } from "@/components/app/page"
import { ErrorBlock, LoadingRows } from "@/components/app/states"
import { StatusDot } from "@/components/app/status"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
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
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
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
import { Textarea } from "@/components/ui/textarea"
import { api, p } from "@/lib/api"
import { formatDate, prettyJson, timeAgo } from "@/lib/format"
import { useProject } from "@/lib/project"
import { queries } from "@/lib/queries"
import { qk, queryClient } from "@/lib/query"
import type { Deployment } from "@/lib/types"
import { cn } from "@/lib/utils"

const SAMPLE = `{
  "dataframe_records": [
    {"feature_1": 0.5, "feature_2": 1.2}
  ]
}`

export default function EndpointPage() {
  const { name = "" } = useParams()
  const { slug } = useProject()
  const navigate = useNavigate()
  const detail = useQuery({
    ...queries.deployment(slug, name),
    refetchInterval: (query) => {
      const status = query.state.data?.deployment.status
      return status === "pending" || status === "deploying" ? 2500 : 15_000
    },
  })
  const [updateOpen, setUpdateOpen] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [rotated, setRotated] = useState<{
    deployment: Deployment
    api_key: string
  } | null>(null)
  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: qk.deployment(slug, name) })
    void queryClient.invalidateQueries({ queryKey: qk.deployments(slug) })
  }
  const action = useMutation({
    mutationFn: ({ path, body }: { path: string; body?: unknown }) =>
      api.post(p(slug, `/deployments/${name}/${path}`), body ?? {}),
    onSuccess: (_, { path }) => {
      invalidate()
      toast.success(
        path === "rollback"
          ? "Rolling back."
          : path === "stop"
            ? "Stopping the endpoint."
            : "Starting the endpoint."
      )
    },
    onError: (error) => toast.error(error.message),
  })
  const rotate = useMutation({
    mutationFn: () =>
      api.post<{ deployment: Deployment; api_key: string }>(
        p(slug, `/deployments/${name}/rotate-key`)
      ),
    onSuccess: (out) => {
      invalidate()
      setRotated(out)
    },
    onError: (error) => toast.error(error.message),
  })
  const remove = useMutation({
    mutationFn: () => api.delete(p(slug, `/deployments/${name}`)),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: qk.deployments(slug) })
      toast.success(`Deleted ${name}.`)
      navigate(`/p/${slug}/serving`)
    },
    onError: (error) => toast.error(error.message),
  })

  if (detail.isPending) {
    return (
      <div className="p-6">
        <LoadingRows rows={6} />
      </div>
    )
  }
  if (detail.error) {
    return (
      <div className="p-6">
        <ErrorBlock error={detail.error} title="Endpoint not found" />
      </div>
    )
  }
  const { deployment: d, revisions, curl } = detail.data
  const stopped = d.status === "stopped"

  return (
    <>
      <PageHeader
        crumbs={[
          { label: "Serving", to: `/p/${slug}/serving` },
          { label: d.name },
        ]}
        title={
          <span className="flex items-center gap-2">
            <Icon
              icon={Rocket01Icon}
              className="size-5 text-muted-foreground"
            />
            {d.name}
          </span>
        }
        actions={
          <>
            <Button variant="outline" onClick={() => setUpdateOpen(true)}>
              Deploy another version
            </Button>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label="Endpoint actions"
                >
                  <Icon icon={MoreHorizontalIcon} />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-52">
                <DropdownMenuGroup>
                  <DropdownMenuItem onSelect={() => rotate.mutate()}>
                    <Icon icon={Key01Icon} />
                    Rotate API key
                  </DropdownMenuItem>
                  {stopped ? (
                    <DropdownMenuItem
                      onSelect={() => action.mutate({ path: "start" })}
                    >
                      <Icon icon={PlayIcon} />
                      Start
                    </DropdownMenuItem>
                  ) : (
                    <DropdownMenuItem
                      onSelect={() => action.mutate({ path: "stop" })}
                    >
                      <Icon icon={StopCircleIcon} />
                      Stop
                    </DropdownMenuItem>
                  )}
                </DropdownMenuGroup>
                <DropdownMenuSeparator />
                <DropdownMenuGroup>
                  <DropdownMenuItem
                    variant="destructive"
                    onSelect={() => setDeleteOpen(true)}
                  >
                    <Icon icon={Delete02Icon} />
                    Delete endpoint
                  </DropdownMenuItem>
                </DropdownMenuGroup>
              </DropdownMenuContent>
            </DropdownMenu>
          </>
        }
        meta={
          <>
            <StatusDot status={d.status} />
            <span>
              Model{" "}
              <Link
                to={`/p/${slug}/models/${d.model_name}`}
                className="text-foreground hover:text-primary"
              >
                {d.model_name} v{d.model_version}
              </Link>
            </span>
            <span>Revision {d.current_revision}</span>
            <span>
              {d.compute_type === "serverless"
                ? `Serverless · ${d.size} · ${d.replicas} replicas`
                : `Machine · ${d.size}`}
            </span>
            <span>Key {d.api_key_prefix}…</span>
          </>
        }
      />
      {d.message ? (
        <div
          className={cn(
            "border-b px-6 py-2 text-xs",
            d.status === "failed"
              ? "bg-destructive/5 text-destructive"
              : "bg-muted/40 text-muted-foreground"
          )}
        >
          {d.message}
        </div>
      ) : null}
      <PageBody>
        <div className="grid gap-6 xl:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle>Call the endpoint</CardTitle>
              <CardDescription>
                Send JSON in MLflow's formats: dataframe_records,
                dataframe_split, instances or inputs.
              </CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              <div className="flex items-center gap-1 rounded-md border bg-code px-2 py-1">
                <Badge variant="secondary" className="font-mono">
                  POST
                </Badge>
                <span className="truncate font-mono text-xs">{d.url}</span>
                <CopyButton
                  value={d.url}
                  label="Copy URL"
                  className="ml-auto"
                />
              </div>
              <CodeBlock code={curl} />
              {d.machine_address ? (
                <p className="text-xs text-muted-foreground">
                  Served from machine at{" "}
                  <span className="font-mono">{d.machine_address}</span>; the
                  platform URL above proxies to it.
                </p>
              ) : null}
            </CardContent>
          </Card>
          <TestPanel
            slug={slug}
            name={name}
            revision={d.current_revision}
            disabled={d.status !== "ready"}
          />
        </div>
        <Section
          title="Revisions"
          description="Each update creates a revision. Rolling back redeploys an earlier revision's model version."
        >
          <div className="overflow-hidden rounded-lg border bg-card">
            <Table>
              <TableHeader>
                <TableRow className="bg-muted/40 hover:bg-muted/40">
                  <TableHead>Revision</TableHead>
                  <TableHead>Model version</TableHead>
                  <TableHead>Reason</TableHead>
                  <TableHead>Deployed</TableHead>
                  <TableHead className="w-32">
                    <span className="sr-only">Actions</span>
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {revisions.map((rev) => (
                  <TableRow key={rev.revision}>
                    <TableCell>
                      <span className="font-mono text-xs font-semibold">
                        #{rev.revision}
                      </span>
                      {rev.revision === d.current_revision ? (
                        <Badge variant="secondary" className="ml-2 font-normal">
                          current
                        </Badge>
                      ) : null}
                    </TableCell>
                    <TableCell className="font-mono text-xs">
                      {rev.model_name} v{rev.model_version}
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {rev.reason}
                      {rev.rolled_back_from
                        ? ` (from #${rev.rolled_back_from})`
                        : ""}
                    </TableCell>
                    <TableCell
                      className="text-muted-foreground"
                      title={formatDate(rev.created_at)}
                    >
                      {timeAgo(rev.created_at)}
                    </TableCell>
                    <TableCell>
                      {rev.model_version !== d.model_version ? (
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={action.isPending}
                          onClick={() =>
                            action.mutate({
                              path: "rollback",
                              body: { revision: rev.revision },
                            })
                          }
                        >
                          <Icon
                            icon={ArrowTurnBackwardIcon}
                            data-icon="inline-start"
                          />
                          Roll back
                        </Button>
                      ) : null}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </Section>
      </PageBody>
      <UpdateDialog
        slug={slug}
        deployment={d}
        open={updateOpen}
        onOpenChange={setUpdateOpen}
        onDone={invalidate}
      />
      <ApiKeyDialog
        slug={slug}
        created={rotated}
        onClose={() => setRotated(null)}
        title="New API key"
      />
      <AlertDialog open={deleteOpen} onOpenChange={setDeleteOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete {d.name}?</AlertDialogTitle>
            <AlertDialogDescription>
              Callers start getting 404 immediately. The model versions stay in
              the registry.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              onClick={() => remove.mutate()}
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}

function TestPanel({
  slug,
  name,
  revision,
  disabled,
}: {
  slug: string
  name: string
  revision: number
  disabled: boolean
}) {
  // null until the user edits: until then the body is the model's saved input example, or a sample
  const [edited, setEdited] = useState<string | null>(null)
  const example = useQuery({
    // per revision: a rollout can serve a model with a different input example
    queryKey: [...qk.deployment(slug, name), "example", revision],
    queryFn: () =>
      api.get<{ payload: unknown }>(p(slug, `/deployments/${name}/example`)),
    enabled: !disabled,
    staleTime: Infinity,
  })
  const payload =
    edited ??
    (example.data?.payload ? prettyJson(example.data.payload) : SAMPLE)
  const test = useMutation({
    mutationFn: () => {
      let body: unknown
      try {
        body = JSON.parse(payload)
      } catch {
        throw new Error("The request body is not valid JSON.")
      }
      return api.post<{
        status_code: number
        latency_ms: number
        response: unknown
      }>(p(slug, `/deployments/${name}/test`), { payload: body })
    },
  })
  const ok = test.data && test.data.status_code < 400
  return (
    <Card>
      <CardHeader>
        <CardTitle>Test</CardTitle>
        <CardDescription>
          {example.data?.payload && edited === null
            ? "Prefilled with the model's input example. Sent from the platform with the endpoint's key."
            : "Sent from the platform with the endpoint's key."}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <Textarea
          aria-label="Request body"
          rows={7}
          spellCheck={false}
          className="bg-code font-mono text-[12px] leading-5"
          value={payload}
          onChange={(e) => setEdited(e.target.value)}
        />
        <div className="flex items-center gap-3">
          <Button
            onClick={() => test.mutate()}
            disabled={disabled || test.isPending}
          >
            {test.isPending ? (
              <Spinner data-icon="inline-start" />
            ) : (
              <Icon icon={SentIcon} data-icon="inline-start" />
            )}
            Send request
          </Button>
          {disabled ? (
            <span className="text-xs text-muted-foreground">
              Available when the endpoint is ready.
            </span>
          ) : null}
          {test.data ? (
            <span
              className={cn(
                "text-xs font-medium tabular",
                ok ? "text-success" : "text-destructive"
              )}
            >
              {test.data.status_code} · {test.data.latency_ms} ms
            </span>
          ) : null}
        </div>
        {test.error ? (
          <p className="text-xs text-destructive">{test.error.message}</p>
        ) : null}
        {test.data ? (
          <CodeBlock
            code={prettyJson(test.data.response)}
            className="max-h-64 overflow-auto"
          />
        ) : null}
      </CardContent>
    </Card>
  )
}

function UpdateDialog({
  slug,
  deployment,
  open,
  onOpenChange,
  onDone,
}: {
  slug: string
  deployment: Deployment
  open: boolean
  onOpenChange: (open: boolean) => void
  onDone: () => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        {open ? (
          <UpdateForm
            slug={slug}
            deployment={deployment}
            onClose={() => onOpenChange(false)}
            onDone={onDone}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  )
}

function UpdateForm({
  slug,
  deployment,
  onClose,
  onDone,
}: {
  slug: string
  deployment: Deployment
  onClose: () => void
  onDone: () => void
}) {
  const model = useQuery(queries.model(slug, deployment.model_name))
  const [picked, setPicked] = useState<string | null>(null)
  const deployed = deployment.model_version
  const versions = (model.data?.versions ?? []).toSorted(
    (a, b) => Number(b.version) - Number(a.version)
  )
  const aliases = versions
    .flatMap((v) => v.aliases.map((alias) => ({ alias, version: v.version })))
    .toSorted(
      (a, b) =>
        Number(b.alias === "production") - Number(a.alias === "production")
    )
  // Until the user picks, choose the first option that changes something: an alias, else the newest other version.
  const fallback =
    aliases.find((a) => a.version !== deployed)?.alias ??
    versions.find((v) => v.version !== deployed)?.version ??
    null
  const target =
    picked ??
    (fallback === null
      ? null
      : aliases.some((a) => a.alias === fallback)
        ? `alias:${fallback}`
        : `version:${fallback}`)
  const update = useMutation({
    mutationFn: (choice: string) => {
      const [kind, value] = choice.split(":")
      return api.post(
        p(slug, `/deployments/${deployment.name}/update`),
        kind === "alias" ? { alias: value } : { version: value }
      )
    },
    onSuccess: () => {
      toast.success(
        "Rolling update started. The current version serves until the new one is ready."
      )
      onDone()
      onClose()
    },
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (target) update.mutate(target)
  }
  return (
    <form onSubmit={submit} className="flex flex-col gap-5">
      <DialogHeader>
        <DialogTitle>Deploy another version</DialogTitle>
        <DialogDescription>
          {deployment.model_name} is at v{deployment.model_version}. The update
          rolls out without downtime.
        </DialogDescription>
      </DialogHeader>
      <FieldGroup>
        <Field data-invalid={update.isError || undefined}>
          <FieldLabel htmlFor="update-target">Version</FieldLabel>
          <Select value={target ?? ""} onValueChange={setPicked}>
            <SelectTrigger id="update-target" className="w-full">
              <SelectValue
                placeholder={
                  model.isPending
                    ? "Loading versions…"
                    : "No other version to deploy"
                }
              />
            </SelectTrigger>
            <SelectContent>
              <SelectGroup>
                <SelectLabel>Aliases</SelectLabel>
                {aliases.length ? (
                  aliases.map(({ alias, version }) => (
                    <SelectItem
                      key={alias}
                      value={`alias:${alias}`}
                      disabled={version === deployed}
                    >
                      {alias} (v{version}
                      {version === deployed ? ", deployed" : ""})
                    </SelectItem>
                  ))
                ) : (
                  <SelectItem value="alias:production" disabled>
                    production (not set)
                  </SelectItem>
                )}
              </SelectGroup>
              <SelectGroup>
                <SelectLabel>Versions</SelectLabel>
                {versions.map((v) => (
                  <SelectItem
                    key={v.version}
                    value={`version:${v.version}`}
                    disabled={v.version === deployed}
                  >
                    v{v.version}
                    {v.version === deployed ? " (deployed)" : ""}
                  </SelectItem>
                ))}
              </SelectGroup>
            </SelectContent>
          </Select>
          {update.error ? (
            <p className="text-xs text-destructive">{update.error.message}</p>
          ) : null}
        </Field>
      </FieldGroup>
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" disabled={!target || update.isPending}>
          {update.isPending ? <Spinner data-icon="inline-start" /> : null}
          Deploy
        </Button>
      </DialogFooter>
    </form>
  )
}
