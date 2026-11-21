import { useMutation, useQuery } from "@tanstack/react-query"
import { useState, type FormEvent } from "react"
import { Link, useSearchParams } from "react-router"
import { Add01Icon, Rocket01Icon } from "@hugeicons/core-free-icons"

import {
  ComputeFields,
  computePayload,
  useCompute,
} from "@/components/app/compute-fields"
import { ApiKeyDialog } from "@/components/app/api-key-dialog"
import { CopyButton } from "@/components/app/copy"
import { Icon } from "@/components/app/icon"
import { PageBody, PageHeader } from "@/components/app/page"
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/app/states"
import { StatusDot } from "@/components/app/status"
import { Button } from "@/components/ui/button"
import {
  Field,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
  FieldSeparator,
} from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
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
import { timeAgo } from "@/lib/format"
import { useProject } from "@/lib/project"
import { queries } from "@/lib/queries"
import { qk, queryClient } from "@/lib/query"
import type { Deployment } from "@/lib/types"

export default function ServingPage() {
  const { slug } = useProject()
  const [params, setParams] = useSearchParams()
  const deployments = useQuery({
    ...queries.deployments(slug),
    refetchInterval: (query) =>
      (query.state.data ?? []).some(
        (d) => d.status === "pending" || d.status === "deploying"
      )
        ? 3000
        : 15_000,
  })
  const [created, setCreated] = useState<{
    deployment: Deployment
    api_key: string
  } | null>(null)
  const open = params.get("new") === "1"
  const setOpen = (value: boolean) => {
    if (value) setParams({ new: "1" }, { replace: true })
    else setParams({}, { replace: true })
  }

  return (
    <>
      <PageHeader
        title="Serving"
        description="REST endpoints for registered models, with API keys, rolling updates and one-click rollback."
        actions={
          <Button onClick={() => setOpen(true)}>
            <Icon icon={Add01Icon} data-icon="inline-start" />
            Create endpoint
          </Button>
        }
      />
      <PageBody>
        {deployments.isPending ? (
          <LoadingRows rows={4} />
        ) : deployments.error ? (
          <ErrorBlock error={deployments.error} />
        ) : deployments.data.length === 0 ? (
          <EmptyBlock
            icon={Rocket01Icon}
            title="No endpoints"
            description="Deploy a registered model version, or whatever version an alias such as production points at."
          >
            <Button onClick={() => setOpen(true)}>Create endpoint</Button>
          </EmptyBlock>
        ) : (
          <div className="overflow-hidden rounded-lg border bg-card">
            <Table>
              <TableHeader>
                <TableRow className="bg-muted/40 hover:bg-muted/40">
                  <TableHead>Endpoint</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Model</TableHead>
                  <TableHead>Compute</TableHead>
                  <TableHead>URL</TableHead>
                  <TableHead>Updated</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {deployments.data.map((d) => (
                  <TableRow key={d.id} className="group">
                    <TableCell>
                      <Link
                        to={`/p/${slug}/serving/${d.name}`}
                        className="font-medium group-hover:text-primary"
                      >
                        {d.name}
                      </Link>
                    </TableCell>
                    <TableCell>
                      <div className="flex flex-col gap-0.5">
                        <StatusDot status={d.status} />
                        {d.message && d.status === "failed" ? (
                          <span
                            className="max-w-56 truncate text-[11px] text-destructive"
                            title={d.message}
                          >
                            {d.message}
                          </span>
                        ) : null}
                      </div>
                    </TableCell>
                    <TableCell>
                      <Link
                        to={`/p/${slug}/models/${d.model_name}`}
                        className="hover:text-primary"
                      >
                        {d.model_name}{" "}
                        <span className="font-mono text-xs text-muted-foreground">
                          v{d.model_version}
                        </span>
                      </Link>
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {d.compute_type === "serverless"
                        ? `Serverless · ${d.size} · ${d.replicas}×`
                        : `Machine · ${d.size}`}
                    </TableCell>
                    <TableCell>
                      <span className="flex max-w-80 items-center gap-1">
                        <span className="truncate font-mono text-[11px] text-muted-foreground">
                          {d.url}
                        </span>
                        <CopyButton value={d.url} label="Copy URL" />
                      </span>
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {timeAgo(d.updated_at)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </PageBody>
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetContent className="gap-0 data-[side=right]:w-full data-[side=right]:sm:max-w-lg">
          {open ? (
            <CreateEndpointForm
              slug={slug}
              initialModel={params.get("model") ?? ""}
              initialVersion={params.get("version") ?? ""}
              onClose={() => setOpen(false)}
              onCreated={(out) => {
                setOpen(false)
                setCreated(out)
              }}
            />
          ) : null}
        </SheetContent>
      </Sheet>
      <ApiKeyDialog
        slug={slug}
        created={created}
        onClose={() => setCreated(null)}
      />
    </>
  )
}

function CreateEndpointForm({
  slug,
  initialModel,
  initialVersion,
  onClose,
  onCreated,
}: {
  slug: string
  initialModel: string
  initialVersion: string
  onClose: () => void
  onCreated: (out: { deployment: Deployment; api_key: string }) => void
}) {
  const models = useQuery(queries.models(slug))
  const [name, setName] = useState(
    initialModel
      ? `${initialModel.toLowerCase().replace(/[^a-z0-9-]+/g, "-")}`
      : ""
  )
  const [model, setModel] = useState(initialModel)
  const [target, setTarget] = useState(
    initialVersion ? `version:${initialVersion}` : "alias:production"
  )
  const compute = useCompute(slug, "serving")
  const [replicas, setReplicas] = useState("2")
  const detail = useQuery({
    ...queries.model(slug, model),
    enabled: Boolean(model),
  })
  const aliases = Object.entries(
    models.data?.find((m) => m.name === model)?.aliases ?? {}
  )
  const versions = (detail.data?.versions ?? []).toSorted(
    (a, b) => Number(b.version) - Number(a.version)
  )

  const create = useMutation({
    mutationFn: () => {
      const [kind, value] = target.split(":")
      return api.post<{ deployment: Deployment; api_key: string }>(
        p(slug, "/deployments"),
        {
          name,
          model,
          version: kind === "version" ? value : null,
          alias: kind === "alias" ? value : null,
          compute: computePayload(compute.value),
          replicas: Number(replicas),
        }
      )
    },
    onSuccess: (out) => {
      void queryClient.invalidateQueries({ queryKey: qk.deployments(slug) })
      onCreated(out)
    },
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    create.mutate()
  }
  return (
    <form onSubmit={submit} className="flex h-full min-h-0 flex-col">
      <SheetHeader className="border-b">
        <SheetTitle>Create endpoint</SheetTitle>
        <SheetDescription>
          The endpoint keeps serving the old version until the new one is ready.
        </SheetDescription>
      </SheetHeader>
      <div className="min-h-0 flex-1 scrollbar-thin overflow-y-auto p-4">
        <FieldGroup>
          <Field data-invalid={create.isError || undefined}>
            <FieldLabel htmlFor="endpoint-name">Name</FieldLabel>
            <Input
              id="endpoint-name"
              required
              pattern="[a-z][a-z0-9-]{1,30}[a-z0-9]"
              placeholder="fraud-scorer"
              value={name}
              onChange={(e) => setName(e.target.value.toLowerCase())}
              aria-invalid={create.isError || undefined}
            />
            <FieldDescription>
              Part of the URL: /serving/{slug}/{name || "name"}/predict
            </FieldDescription>
          </Field>
          <Field>
            <FieldLabel htmlFor="endpoint-model">Model</FieldLabel>
            <Select
              value={model}
              onValueChange={(value) => {
                setModel(value)
                setTarget("alias:production")
              }}
            >
              <SelectTrigger id="endpoint-model" className="w-full">
                <SelectValue
                  placeholder={
                    models.isPending
                      ? "Loading models…"
                      : "Choose a registered model"
                  }
                />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  {(models.data ?? []).map((m) => (
                    <SelectItem key={m.name} value={m.name}>
                      {m.name}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
          </Field>
          {model ? (
            <Field>
              <FieldLabel htmlFor="endpoint-version">Version</FieldLabel>
              <Select value={target} onValueChange={setTarget}>
                <SelectTrigger id="endpoint-version" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {aliases.length ? (
                    <SelectGroup>
                      <SelectLabel>Aliases</SelectLabel>
                      {aliases.map(([alias, version]) => (
                        <SelectItem key={alias} value={`alias:${alias}`}>
                          {alias} (now v{version})
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  ) : (
                    <SelectGroup>
                      <SelectLabel>Aliases</SelectLabel>
                      <SelectItem value="alias:production" disabled>
                        production (not set yet)
                      </SelectItem>
                    </SelectGroup>
                  )}
                  <SelectGroup>
                    <SelectLabel>Versions</SelectLabel>
                    {versions.map((v) => (
                      <SelectItem
                        key={v.version}
                        value={`version:${v.version}`}
                      >
                        v{v.version}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
              <FieldDescription>
                An alias is resolved to its version now; later alias moves do
                not redeploy by themselves.
              </FieldDescription>
            </Field>
          ) : null}
          <FieldSeparator />
          <ComputeFields choice={compute} />
          {compute.value.type === "serverless" ? (
            <Field>
              <FieldLabel htmlFor="replicas">Replicas</FieldLabel>
              <Select value={replicas} onValueChange={setReplicas}>
                <SelectTrigger id="replicas" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    {["1", "2", "3", "4"].map((n) => (
                      <SelectItem key={n} value={n}>
                        {n} {n === "1" ? "replica" : "replicas"}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
              <FieldDescription>
                Two or more keep the endpoint up during node failures and
                updates.
              </FieldDescription>
            </Field>
          ) : null}
          {create.error ? (
            <FieldError>{create.error.message}</FieldError>
          ) : null}
        </FieldGroup>
      </div>
      <SheetFooter className="flex-row justify-end border-t">
        <Button type="button" variant="outline" onClick={onClose}>
          Cancel
        </Button>
        <Button
          type="submit"
          disabled={create.isPending || !model || !compute.complete}
        >
          {create.isPending ? <Spinner data-icon="inline-start" /> : null}
          Create endpoint
        </Button>
      </SheetFooter>
    </form>
  )
}
