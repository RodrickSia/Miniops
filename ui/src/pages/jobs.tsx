import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query"
import { useDeferredValue, useState, type FormEvent } from "react"
import { useNavigate, useSearchParams } from "react-router"
import {
  Add01Icon,
  Search01Icon,
  WorkflowSquare10Icon,
} from "@hugeicons/core-free-icons"

import {
  ComputeFields,
  computePayload,
  EnvironmentField,
  useCompute,
} from "@/components/app/compute-fields"
import { Icon } from "@/components/app/icon"
import { PageBody, PageHeader } from "@/components/app/page"
import { RunsTable } from "@/components/app/runs-table"
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/app/states"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Field,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
  FieldLegend,
  FieldSeparator,
  FieldSet,
} from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
} from "@/components/ui/input-group"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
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
import { Textarea } from "@/components/ui/textarea"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { api, p } from "@/lib/api"
import { useProject } from "@/lib/project"
import { queries } from "@/lib/queries"
import { queryClient } from "@/lib/query"
import type { Run } from "@/lib/types"

const PAGE = 50
const STATUS_FILTERS: Record<string, string> = {
  all: "",
  active: "queued,scheduled,running",
  succeeded: "succeeded",
  failed: "failed,cancelled",
}

export default function JobsPage() {
  const { slug } = useProject()
  const [params, setParams] = useSearchParams()
  const [search, setSearch] = useState("")
  const q = useDeferredValue(search)
  const status = params.get("status") ?? "all"
  const kind = params.get("kind") ?? "job"
  const page = Number(params.get("page") ?? 0)
  const [open, setOpen] = useState(params.get("new") === "1")

  const runs = useQuery({
    ...queries.runs(slug, {
      kind,
      status: STATUS_FILTERS[status],
      q,
      limit: PAGE,
      offset: page * PAGE,
    }),
    placeholderData: keepPreviousData,
    refetchInterval: 5000,
  })
  const setParam = (key: string, value: string) => {
    const next = new URLSearchParams(params)
    next.set(key, value)
    next.delete("page")
    next.delete("new")
    setParams(next, { replace: true })
  }
  const total = runs.data?.total ?? 0

  return (
    <>
      <PageHeader
        title="Jobs"
        description="Batch runs of your training code. Every run records its code version, data version, image and logs."
        actions={
          <Button onClick={() => setOpen(true)}>
            <Icon icon={Add01Icon} data-icon="inline-start" />
            Create job
          </Button>
        }
      />
      <PageBody className="gap-4">
        <div className="flex flex-wrap items-center gap-2">
          <InputGroup className="w-72">
            <InputGroupAddon>
              <Icon icon={Search01Icon} />
            </InputGroupAddon>
            <InputGroupInput
              placeholder="Filter by name"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              aria-label="Filter runs by name"
            />
          </InputGroup>
          <ToggleGroup
            type="single"
            variant="outline"
            value={status}
            onValueChange={(v) => v && setParam("status", v)}
          >
            <ToggleGroupItem value="all">All</ToggleGroupItem>
            <ToggleGroupItem value="active">Active</ToggleGroupItem>
            <ToggleGroupItem value="succeeded">Succeeded</ToggleGroupItem>
            <ToggleGroupItem value="failed">Failed</ToggleGroupItem>
          </ToggleGroup>
          <Select value={kind} onValueChange={(v) => setParam("kind", v)}>
            <SelectTrigger className="w-44" aria-label="Run type">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectGroup>
                <SelectItem value="job">Jobs</SelectItem>
                <SelectItem value="job,notebook,serving,build,terraform">
                  All run types
                </SelectItem>
                <SelectItem value="build">Environment builds</SelectItem>
                <SelectItem value="terraform">Machine provisioning</SelectItem>
              </SelectGroup>
            </SelectContent>
          </Select>
          <span className="ml-auto text-xs text-muted-foreground tabular">
            {total
              ? `${page * PAGE + 1}–${Math.min(total, (page + 1) * PAGE)} of ${total}`
              : null}
          </span>
        </div>
        {runs.isPending ? (
          <LoadingRows rows={6} />
        ) : runs.error ? (
          <ErrorBlock error={runs.error} />
        ) : runs.data.items.length === 0 ? (
          <EmptyBlock
            icon={WorkflowSquare10Icon}
            title={q || status !== "all" ? "No runs match" : "No jobs yet"}
            description="Run a Python script on serverless compute or one of your machines. You can also submit from the mb CLI or CI."
          >
            <Button onClick={() => setOpen(true)}>Create job</Button>
          </EmptyBlock>
        ) : (
          <RunsTable
            slug={slug}
            runs={runs.data.items}
            showKind={kind !== "job"}
          />
        )}
        {total > PAGE ? (
          <div className="flex justify-end gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={page === 0}
              onClick={() =>
                setParams({
                  ...Object.fromEntries(params),
                  page: String(page - 1),
                })
              }
            >
              Previous
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={(page + 1) * PAGE >= total}
              onClick={() =>
                setParams({
                  ...Object.fromEntries(params),
                  page: String(page + 1),
                })
              }
            >
              Next
            </Button>
          </div>
        ) : null}
      </PageBody>
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetContent className="gap-0 data-[side=right]:w-full data-[side=right]:sm:max-w-xl">
          {open ? (
            <CreateJobForm slug={slug} onClose={() => setOpen(false)} />
          ) : null}
        </SheetContent>
      </Sheet>
    </>
  )
}

const SAMPLE = `import os
import mlflow
from sklearn.datasets import load_iris
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import train_test_split

X, y = load_iris(return_X_y=True)
X_train, X_test, y_train, y_test = train_test_split(X, y, random_state=0)
C = float(os.environ.get("MB_PARAM_C", "1.0"))

with mlflow.start_run():
    model = LogisticRegression(C=C, max_iter=500).fit(X_train, y_train)
    mlflow.log_param("C", C)
    mlflow.log_metric("accuracy", model.score(X_test, y_test))
    mlflow.sklearn.log_model(model, name="model", input_example=X_test[:2])
`

function parseParams(text: string): Record<string, string | number | boolean> {
  const out: Record<string, string | number | boolean> = {}
  for (const raw of text.split("\n")) {
    const line = raw.trim()
    if (!line || line.startsWith("#")) continue
    const eq = line.indexOf("=")
    if (eq < 1)
      throw new Error(`Parameter lines look like name=value: "${line}"`)
    const key = line.slice(0, eq).trim()
    const value = line.slice(eq + 1).trim()
    out[key] =
      value === "true"
        ? true
        : value === "false"
          ? false
          : value !== "" && !Number.isNaN(Number(value))
            ? Number(value)
            : value
  }
  return out
}

function CreateJobForm({
  slug,
  onClose,
}: {
  slug: string
  onClose: () => void
}) {
  const navigate = useNavigate()
  const datasets = useQuery(queries.datasets(slug))
  const secrets = useQuery(queries.secrets(slug))
  const [name, setName] = useState("train")
  const [sourceType, setSourceType] = useState<"inline" | "bundle" | "git">(
    "inline"
  )
  const [code, setCode] = useState(SAMPLE)
  const [file, setFile] = useState<File | null>(null)
  const [gitUrl, setGitUrl] = useState("")
  const [gitRef, setGitRef] = useState("main")
  const [entrypoint, setEntrypoint] = useState("python main.py")
  const [environment, setEnvironment] = useState("py311-sklearn")
  const compute = useCompute(slug, "runner")
  const [dataset, setDataset] = useState("none")
  const [paramsText, setParamsText] = useState("C=1.0")
  const [experiment, setExperiment] = useState("")
  const [requirements, setRequirements] = useState("")
  const [useSecrets, setUseSecrets] = useState<string[]>([])
  const [timeout, setTimeoutMinutes] = useState("")

  const submit = useMutation({
    mutationFn: async () => {
      const params = parseParams(paramsText)
      let source: Record<string, unknown>
      if (sourceType === "inline") source = { type: "inline", code }
      else if (sourceType === "git")
        source = { type: "git", git_url: gitUrl, git_ref: gitRef || null }
      else {
        if (!file)
          throw new Error("Choose a .py file or a .tar.gz of your project.")
        const form = new FormData()
        form.append("file", file)
        const uploaded = await api.upload<{ bundle_key: string }>(
          p(slug, "/sources"),
          form
        )
        source = { type: "bundle", bundle_key: uploaded.bundle_key }
      }
      return api.post<Run>(p(slug, "/jobs"), {
        name,
        source,
        entrypoint,
        environment,
        compute: computePayload(compute.value),
        params,
        requirements,
        secrets: useSecrets,
        dataset: dataset === "none" ? null : { name: dataset },
        experiment: experiment || null,
        timeout_seconds: timeout ? Number(timeout) * 60 : null,
      })
    },
    onSuccess: (run) => {
      void queryClient.invalidateQueries({ queryKey: ["runs", slug] })
      onClose()
      navigate(`/p/${slug}/runs/${run.id}`)
    },
  })

  const onFile = (f: File | null) => {
    setFile(f)
    if (f && f.name.endsWith(".py")) setEntrypoint(`python ${f.name}`)
  }
  const handle = (event: FormEvent) => {
    event.preventDefault()
    submit.mutate()
  }

  return (
    <form onSubmit={handle} className="flex h-full min-h-0 flex-col">
      <SheetHeader className="border-b">
        <SheetTitle>Create job</SheetTitle>
        <SheetDescription>
          The job runs once now. Re-run it from its page, or submit it from CI
          with the mb CLI.
        </SheetDescription>
      </SheetHeader>
      <div className="min-h-0 flex-1 scrollbar-thin overflow-y-auto p-4">
        <FieldGroup>
          <Field>
            <FieldLabel htmlFor="job-name">Name</FieldLabel>
            <Input
              id="job-name"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </Field>
          <FieldSet>
            <FieldLegend variant="label">Code</FieldLegend>
            <ToggleGroup
              type="single"
              variant="outline"
              value={sourceType}
              onValueChange={(v) => v && setSourceType(v as typeof sourceType)}
              className="w-full"
            >
              <ToggleGroupItem value="inline" className="flex-1">
                Write a script
              </ToggleGroupItem>
              <ToggleGroupItem value="bundle" className="flex-1">
                Upload files
              </ToggleGroupItem>
              <ToggleGroupItem value="git" className="flex-1">
                Git repository
              </ToggleGroupItem>
            </ToggleGroup>
            {sourceType === "inline" ? (
              <Field>
                <Textarea
                  aria-label="Script"
                  rows={16}
                  wrap="off"
                  spellCheck={false}
                  className="field-sizing-fixed max-w-full bg-code font-mono text-[12px] leading-5 [tab-size:4]"
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                />
                <FieldDescription>
                  Saved as main.py. Parameters arrive as MB_PARAM_NAME
                  environment variables.
                </FieldDescription>
              </Field>
            ) : sourceType === "bundle" ? (
              <Field>
                <Input
                  type="file"
                  accept=".py,.tar.gz,.tgz"
                  aria-label="Source file"
                  onChange={(e) => onFile(e.target.files?.[0] ?? null)}
                />
                <FieldDescription>
                  A single .py file, or your project folder as .tar.gz (up to 50
                  MB).
                </FieldDescription>
              </Field>
            ) : (
              <div className="grid grid-cols-[1fr_8rem] gap-2">
                <Field>
                  <FieldLabel htmlFor="git-url">Repository URL</FieldLabel>
                  <Input
                    id="git-url"
                    required
                    placeholder="https://github.com/org/repo.git"
                    value={gitUrl}
                    onChange={(e) => setGitUrl(e.target.value)}
                  />
                </Field>
                <Field>
                  <FieldLabel htmlFor="git-ref">Branch or commit</FieldLabel>
                  <Input
                    id="git-ref"
                    value={gitRef}
                    onChange={(e) => setGitRef(e.target.value)}
                  />
                </Field>
              </div>
            )}
          </FieldSet>
          <Field>
            <FieldLabel htmlFor="entrypoint">Command</FieldLabel>
            <Input
              id="entrypoint"
              className="font-mono"
              value={entrypoint}
              onChange={(e) => setEntrypoint(e.target.value)}
            />
          </Field>
          <FieldSeparator />
          <EnvironmentField
            slug={slug}
            value={environment}
            onChange={setEnvironment}
          />
          <ComputeFields choice={compute} />
          <FieldSeparator />
          <Field>
            <FieldLabel htmlFor="dataset">Dataset</FieldLabel>
            <Select value={dataset} onValueChange={setDataset}>
              <SelectTrigger id="dataset" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  <SelectItem value="none">No dataset</SelectItem>
                  {(datasets.data ?? []).map((ds) => (
                    <SelectItem key={ds.id} value={ds.name}>
                      {ds.name} (latest, v{ds.latest?.version ?? 0})
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
            <FieldDescription>
              Downloaded before the run; its path is in MB_DATASET_PATH. The
              version is recorded for lineage.
            </FieldDescription>
          </Field>
          <Field
            data-invalid={
              submit.error?.message.startsWith("Parameter") || undefined
            }
          >
            <FieldLabel htmlFor="params">Parameters</FieldLabel>
            <Textarea
              id="params"
              rows={3}
              className="font-mono text-[12px]"
              placeholder={"learning_rate=0.01\nepochs=10"}
              value={paramsText}
              onChange={(e) => setParamsText(e.target.value)}
            />
            <FieldDescription>
              One name=value per line. Logged to MLflow as run parameters.
            </FieldDescription>
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field>
              <FieldLabel htmlFor="experiment">Experiment</FieldLabel>
              <Input
                id="experiment"
                placeholder={name || "Default"}
                value={experiment}
                onChange={(e) => setExperiment(e.target.value)}
              />
            </Field>
            <Field>
              <FieldLabel htmlFor="timeout">Time limit (minutes)</FieldLabel>
              <Input
                id="timeout"
                type="number"
                min={1}
                placeholder="No limit"
                value={timeout}
                onChange={(e) => setTimeoutMinutes(e.target.value)}
              />
            </Field>
          </div>
          <Field>
            <FieldLabel htmlFor="requirements">Extra packages</FieldLabel>
            <Textarea
              id="requirements"
              rows={2}
              className="font-mono text-[12px]"
              placeholder="xgboost==2.1.4"
              value={requirements}
              onChange={(e) => setRequirements(e.target.value)}
            />
          </Field>
          {secrets.data && secrets.data.length > 0 ? (
            <FieldSet>
              <FieldLegend variant="label">Secrets</FieldLegend>
              <FieldDescription>
                Passed as environment variables and masked in logs.
              </FieldDescription>
              <FieldGroup className="gap-2">
                {secrets.data.map((secret) => (
                  <Field key={secret.name} orientation="horizontal">
                    <Checkbox
                      id={`secret-${secret.name}`}
                      checked={useSecrets.includes(secret.name)}
                      onCheckedChange={(checked) =>
                        setUseSecrets((list) =>
                          checked
                            ? [...list, secret.name]
                            : list.filter((n) => n !== secret.name)
                        )
                      }
                    />
                    <FieldLabel
                      htmlFor={`secret-${secret.name}`}
                      className="font-mono font-normal"
                    >
                      {secret.name}
                    </FieldLabel>
                  </Field>
                ))}
              </FieldGroup>
            </FieldSet>
          ) : null}
          {submit.error ? (
            <FieldError>{submit.error.message}</FieldError>
          ) : null}
        </FieldGroup>
      </div>
      <SheetFooter className="flex-row justify-end border-t">
        <Button type="button" variant="outline" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" disabled={submit.isPending || !compute.complete}>
          {submit.isPending ? <Spinner data-icon="inline-start" /> : null}
          Run job
        </Button>
      </SheetFooter>
    </form>
  )
}
