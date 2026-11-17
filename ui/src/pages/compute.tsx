import { useMutation, useQuery } from "@tanstack/react-query"
import { useState, type FormEvent } from "react"
import { Link, useSearchParams } from "react-router"
import { toast } from "sonner"
import {
  Add01Icon,
  ComputerIcon,
  CpuIcon,
  Delete02Icon,
  Key01Icon,
  LinkSquare02Icon,
  MoreHorizontalIcon,
  Notebook01Icon,
  StopCircleIcon,
  Tag01Icon,
} from "@hugeicons/core-free-icons"

import { CodeBlock } from "@/components/app/copy"
import { Icon } from "@/components/app/icon"
import { PageBody, PageHeader } from "@/components/app/page"
import { StartServerDialog } from "@/components/app/start-server-dialog"
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/app/states"
import { StatusDot } from "@/components/app/status"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Checkbox } from "@/components/ui/checkbox"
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
import {
  Field,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
  FieldLegend,
  FieldSet,
} from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Progress } from "@/components/ui/progress"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { api, p } from "@/lib/api"
import { duration, metric, timeAgo } from "@/lib/format"
import { useProject } from "@/lib/project"
import { qk, queryClient } from "@/lib/query"
import type {
  ComputeOverview,
  Machine,
  NotebookServer,
  Registration,
} from "@/lib/types"

const LABELS = ["runner", "notebook", "serving"] as const
const ACTIVE = new Set(["queued", "scheduled", "running"])

export default function ComputePage() {
  const project = useProject()
  const slug = project.slug
  const [params, setParams] = useSearchParams()
  const tab =
    params.get("tab") ??
    (params.get("new") === "machine" ? "machines" : "servers")
  const [startOpen, setStartOpen] = useState(params.get("new") === "server")
  const [addOpen, setAddOpen] = useState(params.get("new") === "machine")

  const compute = useQuery({
    queryKey: qk.compute(slug),
    queryFn: () => api.get<ComputeOverview>(p(slug, "/compute")),
    refetchInterval: 10_000,
  })

  return (
    <>
      <PageHeader
        title="Compute"
        description="Serverless capacity on the platform cluster, plus machines you bring: your own servers or EC2 in your AWS account."
        actions={
          <>
            <Button variant="outline" onClick={() => setAddOpen(true)}>
              <Icon icon={ComputerIcon} data-icon="inline-start" />
              Add machine
            </Button>
            <Button onClick={() => setStartOpen(true)}>
              <Icon icon={Notebook01Icon} data-icon="inline-start" />
              Start notebook server
            </Button>
          </>
        }
      />
      <PageBody>
        <QuotaCards overview={compute.data} />
        <Tabs
          value={tab}
          onValueChange={(value) =>
            setParams({ tab: value }, { replace: true })
          }
        >
          <TabsList>
            <TabsTrigger value="servers">Notebook servers</TabsTrigger>
            <TabsTrigger value="machines">Machines</TabsTrigger>
          </TabsList>
          <TabsContent value="servers" className="pt-3">
            <ServersTab slug={slug} onStart={() => setStartOpen(true)} />
          </TabsContent>
          <TabsContent value="machines" className="pt-3">
            {compute.isPending ? (
              <LoadingRows rows={3} />
            ) : compute.error ? (
              <ErrorBlock error={compute.error} />
            ) : (
              <MachinesTab
                slug={slug}
                machines={compute.data.machines}
                isAdmin={project.role === "admin"}
                onAdd={() => setAddOpen(true)}
              />
            )}
          </TabsContent>
        </Tabs>
      </PageBody>
      <StartServerDialog
        slug={slug}
        open={startOpen}
        onOpenChange={setStartOpen}
      />
      <AddMachineDialog
        slug={slug}
        open={addOpen}
        onOpenChange={setAddOpen}
        instanceTypes={compute.data?.ec2_instance_types ?? []}
        awsConnected={Boolean(project.aws_role_arn)}
      />
    </>
  )
}

function QuotaCards({ overview }: { overview: ComputeOverview | undefined }) {
  const online =
    overview?.machines.filter(
      (m) => m.status === "online" || m.status === "busy"
    ).length ?? 0
  return (
    <div className="grid gap-3 md:grid-cols-3">
      <Card size="sm">
        <CardHeader>
          <CardDescription>Serverless</CardDescription>
          <CardTitle className="flex items-center gap-2">
            {overview ? (
              <StatusDot
                status={overview.serverless_enabled ? "ready" : "stopped"}
                label={
                  overview.serverless_enabled ? "Available" : "Not configured"
                }
              />
            ) : (
              "—"
            )}
          </CardTitle>
        </CardHeader>
        <CardContent className="text-xs text-muted-foreground">
          {overview?.sizes
            .map((s) => `${s.name} ${s.cpu} CPU / ${s.memory_mb / 1024} GB`)
            .join(" · ")}
        </CardContent>
      </Card>
      <UsageCard
        label="Concurrent serverless jobs"
        used={overview?.usage.concurrent_runs}
        limit={overview?.quota.max_concurrent_runs}
        hint="Serverless jobs and image builds hold a slot while they run."
      />
      <UsageCard
        label="CPU hours today"
        used={overview?.usage.cpu_hours_today}
        limit={overview?.quota.max_cpu_hours_per_day}
        hint={`${online} machine${online === 1 ? "" : "s"} online. Machine time is not metered.`}
      />
    </div>
  )
}

function UsageCard({
  label,
  used,
  limit,
  hint,
}: {
  label: string
  used: number | undefined
  limit: number | undefined
  hint: string
}) {
  const pct =
    used !== undefined && limit ? Math.min(100, (used / limit) * 100) : 0
  return (
    <Card size="sm">
      <CardHeader>
        <CardDescription>{label}</CardDescription>
        <CardTitle className="tabular">
          {used === undefined ? "—" : metric(Math.round(used * 100) / 100)}
          <span className="text-sm font-normal text-muted-foreground">
            {" "}
            / {limit === undefined ? "—" : metric(limit)}
          </span>
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        <Progress value={pct} />
        <span className="text-xs text-muted-foreground">{hint}</span>
      </CardContent>
    </Card>
  )
}

function ServersTab({ slug, onStart }: { slug: string; onStart: () => void }) {
  const servers = useQuery({
    queryKey: qk.servers(slug),
    queryFn: () => api.get<NotebookServer[]>(p(slug, "/notebook-servers")),
    refetchInterval: 5000,
  })
  const stop = useMutation({
    mutationFn: (id: string) =>
      api.post(p(slug, `/notebook-servers/${id}/stop`)),
    onSuccess: () => {
      toast.success("The server is stopping.")
      void queryClient.invalidateQueries({ queryKey: qk.servers(slug) })
    },
    onError: (error) => toast.error(error.message),
  })
  if (servers.isPending) return <LoadingRows rows={3} />
  if (servers.error) return <ErrorBlock error={servers.error} />
  if (servers.data.length === 0) {
    return (
      <EmptyBlock
        icon={Notebook01Icon}
        title="No notebook servers"
        description="Start one to run notebook cells. Each member gets one serverless server per project."
      >
        <Button onClick={onStart}>Start notebook server</Button>
      </EmptyBlock>
    )
  }
  return (
    <div className="overflow-hidden rounded-lg border bg-card">
      <Table>
        <TableHeader>
          <TableRow className="bg-muted/40 hover:bg-muted/40">
            <TableHead>Server</TableHead>
            <TableHead>Status</TableHead>
            <TableHead>Compute</TableHead>
            <TableHead>Environment</TableHead>
            <TableHead>Owner</TableHead>
            <TableHead>Uptime</TableHead>
            <TableHead className="w-10">
              <span className="sr-only">Actions</span>
            </TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {servers.data.map((server) => (
            <TableRow key={server.id}>
              <TableCell>
                <Link
                  to={`/p/${slug}/runs/${server.id}`}
                  className="font-medium hover:text-primary"
                >
                  {server.name}
                </Link>
              </TableCell>
              <TableCell>
                <div className="flex flex-col gap-0.5">
                  <StatusDot status={server.status} />
                  {server.message && !ACTIVE.has(server.status) ? (
                    <span
                      className="max-w-64 truncate text-[11px] text-muted-foreground"
                      title={server.message}
                    >
                      {server.message}
                    </span>
                  ) : null}
                </div>
              </TableCell>
              <TableCell className="text-muted-foreground">
                {server.compute_type === "serverless"
                  ? "Serverless"
                  : "Machine"}{" "}
                · {server.size}
              </TableCell>
              <TableCell className="text-muted-foreground">
                {server.environment ?? "—"}
              </TableCell>
              <TableCell className="text-muted-foreground">
                {server.owner ?? "—"}
              </TableCell>
              <TableCell className="text-muted-foreground tabular">
                {server.started_at
                  ? duration(server.started_at, server.finished_at)
                  : "—"}
              </TableCell>
              <TableCell>
                {ACTIVE.has(server.status) ? (
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        aria-label={`Actions for ${server.name}`}
                      >
                        <Icon icon={MoreHorizontalIcon} />
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end" className="w-48">
                      <DropdownMenuGroup>
                        {server.status === "running" ? (
                          <DropdownMenuItem asChild>
                            <a
                              href={`/api/projects/${slug}/notebook-servers/${server.id}/proxy/lab`}
                              target="_blank"
                              rel="noreferrer"
                            >
                              <Icon icon={LinkSquare02Icon} />
                              Open JupyterLab
                            </a>
                          </DropdownMenuItem>
                        ) : null}
                        <DropdownMenuItem
                          variant="destructive"
                          onSelect={() => stop.mutate(server.id)}
                        >
                          <Icon icon={StopCircleIcon} />
                          Stop
                        </DropdownMenuItem>
                      </DropdownMenuGroup>
                    </DropdownMenuContent>
                  </DropdownMenu>
                ) : null}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}

function machineSpecs(machine: Machine) {
  const s = machine.specs as {
    cpu_count?: number
    memory_mb?: number
    os?: string
    arch?: string
  }
  if (!s.cpu_count) return machine.instance_type ?? "—"
  return `${s.cpu_count} CPU · ${Math.round((s.memory_mb ?? 0) / 1024)} GB${s.arch ? ` · ${s.arch}` : ""}`
}

function MachinesTab({
  slug,
  machines,
  isAdmin,
  onAdd,
}: {
  slug: string
  machines: Machine[]
  isAdmin: boolean
  onAdd: () => void
}) {
  const [registration, setRegistration] = useState<Registration | null>(null)
  const [labelsFor, setLabelsFor] = useState<Machine | null>(null)
  const invalidate = () =>
    queryClient.invalidateQueries({ queryKey: qk.compute(slug) })
  const remove = useMutation({
    mutationFn: (id: string) => api.delete<Machine>(p(slug, `/machines/${id}`)),
    onSuccess: (machine) => {
      toast.success(
        machine.type === "ec2"
          ? "Destroying the instance with Terraform."
          : "Machine removed. Its agent can no longer connect."
      )
      void invalidate()
    },
    onError: (error) => toast.error(error.message),
  })
  const newToken = useMutation({
    mutationFn: (id: string) =>
      api.post<Registration>(p(slug, `/machines/${id}/registration-token`)),
    onSuccess: setRegistration,
    onError: (error) => toast.error(error.message),
  })
  const visible = machines.filter((m) => m.status !== "terminated")
  if (visible.length === 0) {
    return (
      <EmptyBlock
        icon={ComputerIcon}
        title="No machines"
        description="Register a server you own with one docker command, or let MiniBricks create an EC2 instance in your AWS account."
      >
        <Button onClick={onAdd}>Add machine</Button>
      </EmptyBlock>
    )
  }
  return (
    <>
      <div className="overflow-hidden rounded-lg border bg-card">
        <Table>
          <TableHeader>
            <TableRow className="bg-muted/40 hover:bg-muted/40">
              <TableHead>Machine</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Labels</TableHead>
              <TableHead>Size</TableHead>
              <TableHead>Load</TableHead>
              <TableHead>Last seen</TableHead>
              <TableHead className="w-10">
                <span className="sr-only">Actions</span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {visible.map((machine) => {
              const m = machine.metrics as {
                cpu_percent?: number
                memory_percent?: number
                running_runs?: number
              }
              return (
                <TableRow key={machine.id}>
                  <TableCell>
                    <div className="flex flex-col">
                      <span className="font-medium">{machine.name}</span>
                      <span className="text-[11px] text-muted-foreground">
                        {machine.type === "ec2"
                          ? `EC2 ${machine.instance_type ?? ""} · ${machine.region ?? ""}`
                          : "Self-hosted"}
                        {machine.address ? ` · ${machine.address}` : ""}
                      </span>
                    </div>
                  </TableCell>
                  <TableCell>
                    <div className="flex flex-col gap-0.5">
                      <StatusDot status={machine.status} />
                      {machine.error ? (
                        <span
                          className="max-w-56 truncate text-[11px] text-destructive"
                          title={machine.error}
                        >
                          {machine.error}
                        </span>
                      ) : null}
                    </div>
                  </TableCell>
                  <TableCell>
                    <div className="flex flex-wrap gap-1">
                      {machine.labels.map((label) => (
                        <Badge
                          key={label}
                          variant="secondary"
                          className="font-normal"
                        >
                          {label}
                        </Badge>
                      ))}
                    </div>
                  </TableCell>
                  <TableCell className="text-muted-foreground">
                    {machineSpecs(machine)}
                  </TableCell>
                  <TableCell className="text-muted-foreground tabular">
                    {m.cpu_percent !== undefined ? (
                      <span>
                        CPU {Math.round(m.cpu_percent)}% · Mem{" "}
                        {Math.round(m.memory_percent ?? 0)}%
                        {m.running_runs ? ` · ${m.running_runs} running` : ""}
                      </span>
                    ) : (
                      "—"
                    )}
                  </TableCell>
                  <TableCell className="text-muted-foreground">
                    {machine.last_heartbeat_at
                      ? timeAgo(machine.last_heartbeat_at)
                      : "Never"}
                  </TableCell>
                  <TableCell>
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button
                          variant="ghost"
                          size="icon-sm"
                          aria-label={`Actions for ${machine.name}`}
                        >
                          <Icon icon={MoreHorizontalIcon} />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end" className="w-56">
                        <DropdownMenuGroup>
                          <DropdownMenuItem
                            onSelect={() => setLabelsFor(machine)}
                          >
                            <Icon icon={Tag01Icon} />
                            Edit labels
                          </DropdownMenuItem>
                          {machine.type === "self_hosted" ? (
                            <DropdownMenuItem
                              onSelect={() => newToken.mutate(machine.id)}
                            >
                              <Icon icon={Key01Icon} />
                              New registration command
                            </DropdownMenuItem>
                          ) : null}
                        </DropdownMenuGroup>
                        {isAdmin ? (
                          <>
                            <DropdownMenuSeparator />
                            <DropdownMenuGroup>
                              <DropdownMenuItem
                                variant="destructive"
                                onSelect={() => remove.mutate(machine.id)}
                              >
                                <Icon icon={Delete02Icon} />
                                {machine.type === "ec2"
                                  ? "Destroy instance"
                                  : "Remove machine"}
                              </DropdownMenuItem>
                            </DropdownMenuGroup>
                          </>
                        ) : null}
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </TableCell>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
      </div>
      <RegistrationDialog
        registration={registration}
        onClose={() => setRegistration(null)}
      />
      <LabelsDialog
        slug={slug}
        machine={labelsFor}
        onClose={() => setLabelsFor(null)}
      />
    </>
  )
}

function LabelPicker({
  value,
  onChange,
}: {
  value: string[]
  onChange: (labels: string[]) => void
}) {
  return (
    <FieldSet>
      <FieldLegend variant="label">Labels</FieldLegend>
      <FieldDescription>
        Which workloads may run on this machine.
      </FieldDescription>
      <FieldGroup className="flex-row gap-4">
        {LABELS.map((label) => (
          <Field key={label} orientation="horizontal" className="w-auto">
            <Checkbox
              id={`label-${label}`}
              checked={value.includes(label)}
              onCheckedChange={(checked) =>
                onChange(
                  checked ? [...value, label] : value.filter((l) => l !== label)
                )
              }
            />
            <FieldLabel
              htmlFor={`label-${label}`}
              className="font-normal capitalize"
            >
              {label === "runner"
                ? "Jobs"
                : label === "notebook"
                  ? "Notebooks"
                  : "Serving"}
            </FieldLabel>
          </Field>
        ))}
      </FieldGroup>
    </FieldSet>
  )
}

function LabelsDialog({
  slug,
  machine,
  onClose,
}: {
  slug: string
  machine: Machine | null
  onClose: () => void
}) {
  return (
    <Dialog
      open={machine !== null}
      onOpenChange={(open) => (open ? undefined : onClose())}
    >
      <DialogContent className="sm:max-w-md">
        {machine ? (
          <LabelsForm
            key={machine.id}
            slug={slug}
            machine={machine}
            onClose={onClose}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  )
}

function LabelsForm({
  slug,
  machine,
  onClose,
}: {
  slug: string
  machine: Machine
  onClose: () => void
}) {
  const [labels, setLabels] = useState(machine.labels)
  const save = useMutation({
    mutationFn: () =>
      api.put(p(slug, `/machines/${machine.id}/labels`), { labels }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: qk.compute(slug) })
      onClose()
    },
  })
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        save.mutate()
      }}
      className="flex flex-col gap-5"
    >
      <DialogHeader>
        <DialogTitle>Labels for {machine.name}</DialogTitle>
        <DialogDescription>
          The scheduler only sends matching work to this machine.
        </DialogDescription>
      </DialogHeader>
      <LabelPicker value={labels} onChange={setLabels} />
      {save.error ? (
        <p className="text-xs text-destructive">{save.error.message}</p>
      ) : null}
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" disabled={save.isPending || labels.length === 0}>
          Save labels
        </Button>
      </DialogFooter>
    </form>
  )
}

function RegistrationDialog({
  registration,
  onClose,
}: {
  registration: Registration | null
  onClose: () => void
}) {
  return (
    <Dialog
      open={registration !== null}
      onOpenChange={(open) => (open ? undefined : onClose())}
    >
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Connect {registration?.machine.name}</DialogTitle>
          <DialogDescription>
            Run this on the machine. It needs Docker and outbound HTTPS only; no
            inbound ports are opened. The command works once and expires{" "}
            {registration?.expires_at
              ? timeAgo(registration.expires_at)
              : "in 24 hours"}
            .
          </DialogDescription>
        </DialogHeader>
        {registration?.install_command ? (
          <CodeBlock code={registration.install_command} wrap />
        ) : null}
        <Alert>
          <Icon icon={CpuIcon} />
          <AlertTitle>What happens next</AlertTitle>
          <AlertDescription>
            The agent registers, then sends a heartbeat every 15 seconds. The
            machine shows as online here within a few seconds and starts taking
            runs that match its labels.
          </AlertDescription>
        </Alert>
        <DialogFooter>
          <Button onClick={onClose}>Done</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function AddMachineDialog({
  slug,
  open,
  onOpenChange,
  instanceTypes,
  awsConnected,
}: {
  slug: string
  open: boolean
  onOpenChange: (open: boolean) => void
  instanceTypes: string[]
  awsConnected: boolean
}) {
  const [registration, setRegistration] = useState<Registration | null>(null)
  return (
    <>
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent className="sm:max-w-lg">
          {open ? (
            <AddMachineForm
              slug={slug}
              instanceTypes={instanceTypes}
              awsConnected={awsConnected}
              onDone={(reg) => {
                onOpenChange(false)
                if (reg.install_command) setRegistration(reg)
                else
                  toast.success(
                    "Provisioning the EC2 instance. It appears online when the agent connects."
                  )
              }}
              onCancel={() => onOpenChange(false)}
            />
          ) : null}
        </DialogContent>
      </Dialog>
      <RegistrationDialog
        registration={registration}
        onClose={() => setRegistration(null)}
      />
    </>
  )
}

function AddMachineForm({
  slug,
  instanceTypes,
  awsConnected,
  onDone,
  onCancel,
}: {
  slug: string
  instanceTypes: string[]
  awsConnected: boolean
  onDone: (registration: Registration) => void
  onCancel: () => void
}) {
  const [type, setType] = useState<"self_hosted" | "ec2">("self_hosted")
  const [name, setName] = useState("")
  const [labels, setLabels] = useState<string[]>([
    "runner",
    "notebook",
    "serving",
  ])
  const [instanceType, setInstanceType] = useState("t3.medium")
  const [region, setRegion] = useState("")
  const create = useMutation({
    mutationFn: () =>
      api.post<Registration>(p(slug, "/machines"), {
        name,
        type,
        labels,
        ...(type === "ec2"
          ? { instance_type: instanceType, region: region || null }
          : {}),
      }),
    onSuccess: (reg) => {
      void queryClient.invalidateQueries({ queryKey: qk.compute(slug) })
      onDone(reg)
    },
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    create.mutate()
  }
  return (
    <form onSubmit={submit} className="flex flex-col gap-5">
      <DialogHeader>
        <DialogTitle>Add a machine</DialogTitle>
        <DialogDescription>
          Machines run your jobs, notebooks and endpoints with Docker. You pay
          for them directly.
        </DialogDescription>
      </DialogHeader>
      <FieldGroup>
        <Field>
          <FieldLabel>Where</FieldLabel>
          <ToggleGroup
            type="single"
            variant="outline"
            value={type}
            onValueChange={(v) => v && setType(v as typeof type)}
            className="w-full"
          >
            <ToggleGroupItem value="self_hosted" className="flex-1">
              A server I run
            </ToggleGroupItem>
            <ToggleGroupItem value="ec2" className="flex-1">
              EC2 in my AWS account
            </ToggleGroupItem>
          </ToggleGroup>
        </Field>
        <Field data-invalid={create.isError || undefined}>
          <FieldLabel htmlFor="machine-name">Name</FieldLabel>
          <Input
            id="machine-name"
            required
            pattern="[a-z][a-z0-9-]{1,30}[a-z0-9]"
            placeholder="gpu-box-1"
            value={name}
            onChange={(e) => setName(e.target.value.toLowerCase())}
            aria-invalid={create.isError || undefined}
          />
          {create.error ? (
            <FieldError>{create.error.message}</FieldError>
          ) : (
            <FieldDescription>
              Lowercase letters, digits and dashes.
            </FieldDescription>
          )}
        </Field>
        {type === "ec2" ? (
          awsConnected ? (
            <div className="grid grid-cols-2 gap-3">
              <Field>
                <FieldLabel htmlFor="instance-type">Instance type</FieldLabel>
                <Select value={instanceType} onValueChange={setInstanceType}>
                  <SelectTrigger id="instance-type" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {instanceTypes.map((t) => (
                        <SelectItem key={t} value={t}>
                          {t}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </Field>
              <Field>
                <FieldLabel htmlFor="region">Region</FieldLabel>
                <Input
                  id="region"
                  placeholder="Platform default"
                  value={region}
                  onChange={(e) => setRegion(e.target.value)}
                />
              </Field>
            </div>
          ) : (
            <Alert>
              <Icon icon={Key01Icon} />
              <AlertTitle>Connect your AWS account first</AlertTitle>
              <AlertDescription>
                Deploy the access role from{" "}
                <Link
                  to={`/p/${slug}/settings?tab=aws`}
                  className="font-medium text-primary underline-offset-4 hover:underline"
                >
                  project settings
                </Link>{" "}
                and save its ARN. MiniBricks then creates the instance with
                Terraform.
              </AlertDescription>
            </Alert>
          )
        ) : null}
        <LabelPicker value={labels} onChange={setLabels} />
      </FieldGroup>
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onCancel}>
          Cancel
        </Button>
        <Button
          type="submit"
          disabled={
            create.isPending ||
            labels.length === 0 ||
            (type === "ec2" && !awsConnected)
          }
        >
          {create.isPending ? (
            <Spinner data-icon="inline-start" />
          ) : (
            <Icon icon={Add01Icon} data-icon="inline-start" />
          )}
          {type === "ec2" ? "Create instance" : "Get install command"}
        </Button>
      </DialogFooter>
    </form>
  )
}
