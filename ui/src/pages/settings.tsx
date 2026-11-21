import { useMutation, useQuery } from "@tanstack/react-query"
import {
  useDeferredValue,
  useState,
  type FormEvent,
  type ReactNode,
} from "react"
import { useNavigate, useSearchParams } from "react-router"
import { toast } from "sonner"
import {
  Delete02Icon,
  InformationCircleIcon,
  LockKeyIcon,
  UserAdd01Icon,
} from "@hugeicons/core-free-icons"

import { CodeBlock } from "@/components/app/copy"
import { Icon } from "@/components/app/icon"
import { PageBody, PageHeader } from "@/components/app/page"
import { ErrorBlock, LoadingRows } from "@/components/app/states"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  Field,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
} from "@/components/ui/field"
import { Input } from "@/components/ui/input"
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
import { Textarea } from "@/components/ui/textarea"
import { useMe } from "@/lib/auth"
import { api, p } from "@/lib/api"
import { initials, timeAgo } from "@/lib/format"
import { useProject } from "@/lib/project"
import { queries } from "@/lib/queries"
import { qk, queryClient } from "@/lib/query"
import type { Project, User } from "@/lib/types"

export default function SettingsPage() {
  const project = useProject()
  const [params, setParams] = useSearchParams()
  const tab = params.get("tab") ?? "general"
  const admin = project.role === "admin"
  return (
    <>
      <PageHeader
        title="Project settings"
        description={`${project.name} · ${project.slug}`}
      />
      <PageBody className="max-w-5xl">
        {admin ? null : (
          <Alert>
            <Icon icon={InformationCircleIcon} />
            <AlertTitle>Only project admins can change settings</AlertTitle>
            <AlertDescription>
              You can see them, and use secrets in your runs.
            </AlertDescription>
          </Alert>
        )}
        <Tabs
          value={tab}
          onValueChange={(value) =>
            setParams({ tab: value }, { replace: true })
          }
        >
          <TabsList>
            <TabsTrigger value="general">General</TabsTrigger>
            <TabsTrigger value="members">Members</TabsTrigger>
            <TabsTrigger value="secrets">Secrets</TabsTrigger>
            <TabsTrigger value="limits">Limits and gate</TabsTrigger>
            <TabsTrigger value="aws">AWS account</TabsTrigger>
          </TabsList>
          <TabsContent value="general" className="pt-4">
            <GeneralTab project={project} admin={admin} />
          </TabsContent>
          <TabsContent value="members" className="pt-4">
            <MembersTab slug={project.slug} admin={admin} />
          </TabsContent>
          <TabsContent value="secrets" className="pt-4">
            <SecretsTab slug={project.slug} admin={admin} />
          </TabsContent>
          <TabsContent value="limits" className="pt-4">
            <LimitsTab project={project} admin={admin} />
          </TabsContent>
          <TabsContent value="aws" className="pt-4">
            <AwsTab project={project} admin={admin} />
          </TabsContent>
        </Tabs>
      </PageBody>
    </>
  )
}

function useProjectPatch(slug: string, success: string) {
  return useMutation({
    mutationFn: (body: Partial<Project>) => api.patch<Project>(p(slug), body),
    onSuccess: (project) => {
      queryClient.setQueryData(qk.project(slug), project)
      void queryClient.invalidateQueries({ queryKey: qk.projects })
      toast.success(success)
    },
  })
}

function SettingsCard({
  title,
  description,
  children,
  footer,
  onSubmit,
}: {
  title: string
  description?: ReactNode
  children: ReactNode
  footer?: ReactNode
  onSubmit?: (event: FormEvent) => void
}) {
  return (
    <Card>
      <form onSubmit={onSubmit} className="flex flex-col gap-4">
        <CardHeader>
          <CardTitle>{title}</CardTitle>
          {description ? (
            <CardDescription>{description}</CardDescription>
          ) : null}
        </CardHeader>
        <CardContent>{children}</CardContent>
        {footer ? (
          <CardFooter className="justify-end gap-2 border-t">
            {footer}
          </CardFooter>
        ) : null}
      </form>
    </Card>
  )
}

function GeneralTab({ project, admin }: { project: Project; admin: boolean }) {
  const navigate = useNavigate()
  const [name, setName] = useState(project.name)
  const [description, setDescription] = useState(project.description)
  const save = useProjectPatch(project.slug, "Project updated.")
  const remove = useMutation({
    mutationFn: () => api.delete(p(project.slug)),
    onSuccess: () => {
      localStorage.removeItem("mb-last-project")
      void queryClient.invalidateQueries({ queryKey: qk.projects })
      toast.success(`Deleted ${project.name}.`)
      navigate("/projects")
    },
    onError: (error) => toast.error(error.message),
  })
  return (
    <div className="flex flex-col gap-6">
      <SettingsCard
        title="Project"
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate({ name, description })
        }}
        footer={
          <Button type="submit" disabled={!admin || save.isPending}>
            {save.isPending ? <Spinner data-icon="inline-start" /> : null}
            Save
          </Button>
        }
      >
        <FieldGroup>
          <Field data-invalid={save.isError || undefined}>
            <FieldLabel htmlFor="project-name">Name</FieldLabel>
            <Input
              id="project-name"
              disabled={!admin}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            {save.error ? <FieldError>{save.error.message}</FieldError> : null}
          </Field>
          <Field>
            <FieldLabel htmlFor="project-description">Description</FieldLabel>
            <Textarea
              id="project-description"
              rows={3}
              disabled={!admin}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </Field>
          <Field>
            <FieldLabel htmlFor="project-slug">Project ID</FieldLabel>
            <Input
              id="project-slug"
              disabled
              value={project.slug}
              className="font-mono"
            />
            <FieldDescription>
              Used in URLs, the Kubernetes namespace proj-{project.slug}, and
              MLflow names. It cannot change.
            </FieldDescription>
          </Field>
        </FieldGroup>
      </SettingsCard>
      {admin ? (
        <Card className="ring-destructive/30">
          <CardHeader>
            <CardTitle>Delete project</CardTitle>
            <CardDescription>
              Removes notebooks, datasets, runs, endpoints and secrets, and
              tears down the project's namespace. Machines must be removed
              first.
            </CardDescription>
          </CardHeader>
          <CardFooter className="justify-end border-t">
            <AlertDialog>
              <AlertDialogTrigger asChild>
                <Button variant="destructive">Delete project</Button>
              </AlertDialogTrigger>
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>Delete {project.name}?</AlertDialogTitle>
                  <AlertDialogDescription>
                    This cannot be undone.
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
          </CardFooter>
        </Card>
      ) : null}
    </div>
  )
}

function MembersTab({ slug, admin }: { slug: string; admin: boolean }) {
  const me = useMe()
  const members = useQuery(queries.members(slug))
  const [username, setUsername] = useState("")
  const [role, setRole] = useState("member")
  const search = useDeferredValue(username)
  const users = useQuery({
    queryKey: ["users", search],
    queryFn: () =>
      api.get<User[]>(`/api/users?q=${encodeURIComponent(search)}`),
    enabled: admin && search.length > 0,
  })
  const invalidate = () =>
    queryClient.invalidateQueries({ queryKey: qk.members(slug) })
  const add = useMutation({
    mutationFn: (body: { username: string; role: string }) =>
      api.post(p(slug, "/members"), body),
    onSuccess: () => {
      setUsername("")
      void invalidate()
    },
  })
  const remove = useMutation({
    mutationFn: (userId: string) => api.delete(p(slug, `/members/${userId}`)),
    onSuccess: () => void invalidate(),
    onError: (error) => toast.error(error.message),
  })
  return (
    <div className="flex flex-col gap-4">
      {admin ? (
        <form
          onSubmit={(e) => {
            e.preventDefault()
            add.mutate({ username, role })
          }}
          className="flex items-end gap-2"
        >
          <FieldGroup className="flex-1">
            <Field data-invalid={add.isError || undefined}>
              <FieldLabel htmlFor="member-username">Add a member</FieldLabel>
              <Input
                id="member-username"
                list="user-options"
                required
                placeholder="username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                aria-invalid={add.isError || undefined}
              />
              <datalist id="user-options">
                {(users.data ?? []).map((u) => (
                  <option key={u.id} value={u.username}>
                    {u.display_name}
                  </option>
                ))}
              </datalist>
              {add.error ? <FieldError>{add.error.message}</FieldError> : null}
            </Field>
          </FieldGroup>
          <Select value={role} onValueChange={setRole}>
            <SelectTrigger className="w-32" aria-label="Role">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectGroup>
                <SelectItem value="member">Member</SelectItem>
                <SelectItem value="admin">Admin</SelectItem>
              </SelectGroup>
            </SelectContent>
          </Select>
          <Button type="submit" disabled={add.isPending}>
            <Icon icon={UserAdd01Icon} data-icon="inline-start" />
            Add
          </Button>
        </form>
      ) : null}
      {members.isPending ? (
        <LoadingRows rows={3} />
      ) : members.error ? (
        <ErrorBlock error={members.error} />
      ) : (
        <div className="overflow-hidden rounded-lg border bg-card">
          <Table>
            <TableHeader>
              <TableRow className="bg-muted/40 hover:bg-muted/40">
                <TableHead>Member</TableHead>
                <TableHead>Role</TableHead>
                <TableHead className="w-28">
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {members.data.map((m) => (
                <TableRow key={m.user.id}>
                  <TableCell>
                    <div className="flex items-center gap-2.5">
                      <Avatar className="size-7">
                        <AvatarFallback className="bg-accent text-[11px] font-semibold text-accent-foreground uppercase">
                          {initials(m.user.display_name || m.user.username)}
                        </AvatarFallback>
                      </Avatar>
                      <div className="flex flex-col">
                        <span className="font-medium">
                          {m.user.display_name || m.user.username}
                          {m.user.id === me.data?.id ? (
                            <span className="text-muted-foreground">
                              {" "}
                              (you)
                            </span>
                          ) : null}
                        </span>
                        <span className="text-xs text-muted-foreground">
                          {m.user.username}
                        </span>
                      </div>
                    </div>
                  </TableCell>
                  <TableCell>
                    {admin ? (
                      <Select
                        value={m.role}
                        onValueChange={(value) =>
                          add.mutate({ username: m.user.username, role: value })
                        }
                      >
                        <SelectTrigger
                          size="sm"
                          className="w-28"
                          aria-label={`Role of ${m.user.username}`}
                        >
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectGroup>
                            <SelectItem value="member">Member</SelectItem>
                            <SelectItem value="admin">Admin</SelectItem>
                          </SelectGroup>
                        </SelectContent>
                      </Select>
                    ) : (
                      <Badge
                        variant={m.role === "admin" ? "secondary" : "outline"}
                      >
                        {m.role}
                      </Badge>
                    )}
                  </TableCell>
                  <TableCell>
                    {admin ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => remove.mutate(m.user.id)}
                      >
                        Remove
                      </Button>
                    ) : null}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  )
}

function SecretsTab({ slug, admin }: { slug: string; admin: boolean }) {
  const secrets = useQuery(queries.secrets(slug))
  const [name, setName] = useState("")
  const [value, setValue] = useState("")
  const invalidate = () =>
    queryClient.invalidateQueries({ queryKey: qk.secrets(slug) })
  const save = useMutation({
    mutationFn: () => api.put(p(slug, `/secrets/${name}`), { value }),
    onSuccess: () => {
      toast.success(`Saved ${name}.`)
      setName("")
      setValue("")
      void invalidate()
    },
  })
  const remove = useMutation({
    mutationFn: (secret: string) => api.delete(p(slug, `/secrets/${secret}`)),
    onSuccess: () => void invalidate(),
    onError: (error) => toast.error(error.message),
  })
  return (
    <div className="flex flex-col gap-4">
      <p className="text-[13px] text-muted-foreground">
        Secrets are encrypted at rest and given to the runs that ask for them as
        environment variables. Values never show in the UI and are masked in
        logs.
      </p>
      {admin ? (
        <form
          onSubmit={(e) => {
            e.preventDefault()
            save.mutate()
          }}
          className="grid items-end gap-2 sm:grid-cols-[14rem_1fr_auto]"
        >
          <Field data-invalid={save.isError || undefined}>
            <FieldLabel htmlFor="secret-name">Name</FieldLabel>
            <Input
              id="secret-name"
              required
              placeholder="KAGGLE_KEY"
              className="font-mono"
              value={name}
              onChange={(e) =>
                setName(
                  e.target.value.toUpperCase().replace(/[^A-Z0-9_]/g, "_")
                )
              }
            />
          </Field>
          <Field>
            <FieldLabel htmlFor="secret-value">Value</FieldLabel>
            <Input
              id="secret-value"
              type="password"
              autoComplete="off"
              required
              value={value}
              onChange={(e) => setValue(e.target.value)}
            />
          </Field>
          <Button type="submit" disabled={save.isPending}>
            <Icon icon={LockKeyIcon} data-icon="inline-start" />
            Save secret
          </Button>
          {save.error ? (
            <FieldError className="sm:col-span-3">
              {save.error.message}
            </FieldError>
          ) : null}
        </form>
      ) : null}
      {secrets.isPending ? (
        <LoadingRows rows={3} />
      ) : secrets.error ? (
        <ErrorBlock error={secrets.error} />
      ) : secrets.data.length === 0 ? (
        <p className="text-[13px] text-muted-foreground">No secrets yet.</p>
      ) : (
        <div className="overflow-hidden rounded-lg border bg-card">
          <Table>
            <TableHeader>
              <TableRow className="bg-muted/40 hover:bg-muted/40">
                <TableHead>Name</TableHead>
                <TableHead>Value</TableHead>
                <TableHead>Updated</TableHead>
                <TableHead className="w-10">
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {secrets.data.map((secret) => (
                <TableRow key={secret.name}>
                  <TableCell className="font-mono text-xs font-medium">
                    {secret.name}
                  </TableCell>
                  <TableCell className="font-mono text-xs text-muted-foreground">
                    ••••••••
                  </TableCell>
                  <TableCell className="text-muted-foreground">
                    {timeAgo(secret.updated_at)}
                  </TableCell>
                  <TableCell>
                    {admin ? (
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        aria-label={`Delete ${secret.name}`}
                        onClick={() => remove.mutate(secret.name)}
                      >
                        <Icon icon={Delete02Icon} />
                      </Button>
                    ) : null}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  )
}

function LimitsTab({ project, admin }: { project: Project; admin: boolean }) {
  const [concurrent, setConcurrent] = useState(
    String(project.max_concurrent_runs)
  )
  const [cpuHours, setCpuHours] = useState(
    String(project.max_cpu_hours_per_day)
  )
  const [gateMetric, setGateMetric] = useState(project.gate_metric)
  const [threshold, setThreshold] = useState(String(project.gate_threshold))
  const [direction, setDirection] = useState(project.gate_direction)
  const save = useProjectPatch(project.slug, "Limits saved.")
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <SettingsCard
        title="Compute limits"
        description="Applied when runs are scheduled. Serverless runs also get a Kubernetes ResourceQuota."
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate({
            max_concurrent_runs: Number(concurrent),
            max_cpu_hours_per_day: Number(cpuHours),
          })
        }}
        footer={
          <Button type="submit" disabled={!admin || save.isPending}>
            Save
          </Button>
        }
      >
        <FieldGroup>
          <Field>
            <FieldLabel htmlFor="max-concurrent">
              Concurrent serverless jobs
            </FieldLabel>
            <Input
              id="max-concurrent"
              type="number"
              min={1}
              max={100}
              disabled={!admin}
              value={concurrent}
              onChange={(e) => setConcurrent(e.target.value)}
            />
          </Field>
          <Field>
            <FieldLabel htmlFor="max-cpu">
              Serverless CPU hours per day
            </FieldLabel>
            <Input
              id="max-cpu"
              type="number"
              min={1}
              step="any"
              disabled={!admin}
              value={cpuHours}
              onChange={(e) => setCpuHours(e.target.value)}
            />
          </Field>
        </FieldGroup>
      </SettingsCard>
      <SettingsCard
        title="Production gate"
        description="A model version can only get the production alias if its metric passes this check."
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate({
            gate_metric: gateMetric,
            gate_threshold: Number(threshold),
            gate_direction: direction,
          })
        }}
        footer={
          <Button type="submit" disabled={!admin || save.isPending}>
            Save
          </Button>
        }
      >
        <FieldGroup>
          <Field>
            <FieldLabel htmlFor="gate-metric">Metric</FieldLabel>
            <Input
              id="gate-metric"
              className="font-mono"
              disabled={!admin}
              value={gateMetric}
              onChange={(e) => setGateMetric(e.target.value)}
            />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field>
              <FieldLabel htmlFor="gate-direction">Must be</FieldLabel>
              <Select
                value={direction}
                onValueChange={(v) =>
                  setDirection(v as Project["gate_direction"])
                }
                disabled={!admin}
              >
                <SelectTrigger id="gate-direction" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    <SelectItem value="max">at least</SelectItem>
                    <SelectItem value="min">at most</SelectItem>
                  </SelectGroup>
                </SelectContent>
              </Select>
            </Field>
            <Field>
              <FieldLabel htmlFor="gate-threshold">Threshold</FieldLabel>
              <Input
                id="gate-threshold"
                type="number"
                step="any"
                disabled={!admin}
                value={threshold}
                onChange={(e) => setThreshold(e.target.value)}
              />
            </Field>
          </div>
          {save.error ? <FieldError>{save.error.message}</FieldError> : null}
        </FieldGroup>
      </SettingsCard>
    </div>
  )
}

function AwsTab({ project, admin }: { project: Project; admin: boolean }) {
  const aws = useQuery({
    queryKey: ["aws", project.slug],
    queryFn: () =>
      api.get<{
        role_arn: string | null
        external_id: string
        platform_account_id: string
        cloudformation_template: string
      }>(p(project.slug, "/aws")),
  })
  const [arn, setArn] = useState(project.aws_role_arn ?? "")
  const save = useProjectPatch(project.slug, "AWS role saved.")
  if (aws.isPending) return <LoadingRows rows={4} />
  if (aws.error) return <ErrorBlock error={aws.error} />
  return (
    <div className="flex flex-col gap-6">
      <ol className="flex flex-col gap-4 text-[13px]">
        <Step n={1} title="Create the access role in your AWS account">
          Deploy this CloudFormation template (CloudFormation → Create stack →
          Upload a template). It lets MiniBricks create and remove runner EC2
          instances, and nothing else. The external ID ties the role to this
          project.
          <CodeBlock
            code={aws.data.cloudformation_template}
            className="mt-2 max-h-72 overflow-auto"
          />
        </Step>
        <Step n={2} title="Save the role ARN">
          Copy RoleArn from the stack outputs.
          <form
            onSubmit={(e) => {
              e.preventDefault()
              save.mutate({ aws_role_arn: arn })
            }}
            className="mt-2 flex items-end gap-2"
          >
            <Field className="flex-1" data-invalid={save.isError || undefined}>
              <FieldLabel htmlFor="aws-role" className="sr-only">
                Role ARN
              </FieldLabel>
              <Input
                id="aws-role"
                className="font-mono"
                placeholder="arn:aws:iam::123456789012:role/MiniBricksAccess-project"
                disabled={!admin}
                value={arn}
                onChange={(e) => setArn(e.target.value.trim())}
              />
              {save.error ? (
                <FieldError>{save.error.message}</FieldError>
              ) : null}
            </Field>
            <Button type="submit" disabled={!admin || save.isPending}>
              Save
            </Button>
          </form>
        </Step>
        <Step n={3} title="Create machines">
          On the Compute page, choose “EC2 in my AWS account”. Instances get an
          egress-only security group, IMDSv2 and the agent preinstalled.
        </Step>
      </ol>
      <p className="text-xs text-muted-foreground">
        External ID{" "}
        <span className="font-mono text-foreground">
          {aws.data.external_id}
        </span>{" "}
        · Platform account{" "}
        <span className="font-mono text-foreground">
          {aws.data.platform_account_id}
        </span>
      </p>
    </div>
  )
}

function Step({
  n,
  title,
  children,
}: {
  n: number
  title: string
  children: ReactNode
}) {
  return (
    <li className="grid grid-cols-[1.75rem_1fr] gap-3">
      <span className="flex size-6 items-center justify-center rounded-full bg-accent font-mono text-[11px] font-semibold text-accent-foreground">
        {n}
      </span>
      <div className="flex min-w-0 flex-col gap-1">
        <span className="font-medium">{title}</span>
        <div className="text-muted-foreground">{children}</div>
      </div>
    </li>
  )
}
