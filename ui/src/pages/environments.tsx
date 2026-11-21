import { useMutation, useQuery } from "@tanstack/react-query"
import { useState, type FormEvent } from "react"
import { Link } from "react-router"
import { toast } from "sonner"
import {
  Add01Icon,
  Delete02Icon,
  PackageIcon,
} from "@hugeicons/core-free-icons"

import { Icon } from "@/components/app/icon"
import { PageBody, PageHeader, Section } from "@/components/app/page"
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/app/states"
import { StatusDot } from "@/components/app/status"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Textarea } from "@/components/ui/textarea"
import { api, p } from "@/lib/api"
import { timeAgo } from "@/lib/format"
import { useProject } from "@/lib/project"
import { queries } from "@/lib/queries"
import { qk, queryClient } from "@/lib/query"
import type { Environment } from "@/lib/types"

export default function EnvironmentsPage() {
  const { slug } = useProject()
  const envs = useQuery({
    ...queries.environments(slug),
    refetchInterval: (query) =>
      (query.state.data ?? []).some((e) => e.status === "building")
        ? 4000
        : false,
  })
  const [open, setOpen] = useState(false)
  const remove = useMutation({
    mutationFn: (id: string) => api.delete(p(slug, `/environments/${id}`)),
    onSuccess: () =>
      void queryClient.invalidateQueries({ queryKey: qk.environments(slug) }),
    onError: (error) => toast.error(error.message),
  })
  const base = (envs.data ?? []).filter((e) => e.kind === "base")
  const custom = (envs.data ?? []).filter((e) => e.kind === "custom")

  return (
    <>
      <PageHeader
        title="Environments"
        description="Container images your code runs in. Custom environments add packages to a base image and are built once, then cached."
        actions={
          <Button onClick={() => setOpen(true)}>
            <Icon icon={Add01Icon} data-icon="inline-start" />
            New environment
          </Button>
        }
      />
      <PageBody>
        {envs.isPending ? (
          <LoadingRows rows={4} />
        ) : envs.error ? (
          <ErrorBlock error={envs.error} />
        ) : (
          <>
            <Section
              title="Base environments"
              description="Maintained by the platform and pre-pulled on every node."
            >
              <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                {base.map((env) => (
                  <Card key={env.id} size="sm">
                    <CardHeader>
                      <CardTitle className="flex items-center gap-2">
                        <Icon
                          icon={PackageIcon}
                          className="size-4 text-primary"
                        />
                        {env.name}
                      </CardTitle>
                      <CardDescription>{env.description}</CardDescription>
                    </CardHeader>
                    <CardFooter className="font-mono text-[11px] break-all text-muted-foreground">
                      {env.image}
                    </CardFooter>
                  </Card>
                ))}
              </div>
            </Section>
            <Section title="Custom environments">
              {custom.length === 0 ? (
                <EmptyBlock
                  icon={PackageIcon}
                  title="No custom environments"
                  description="Add the packages your project needs as requirements.txt or conda.yaml."
                >
                  <Button onClick={() => setOpen(true)}>New environment</Button>
                </EmptyBlock>
              ) : (
                <div className="overflow-hidden rounded-lg border bg-card">
                  <Table>
                    <TableHeader>
                      <TableRow className="bg-muted/40 hover:bg-muted/40">
                        <TableHead>Environment</TableHead>
                        <TableHead>Status</TableHead>
                        <TableHead>Based on</TableHead>
                        <TableHead>Packages</TableHead>
                        <TableHead>Created</TableHead>
                        <TableHead className="w-10">
                          <span className="sr-only">Actions</span>
                        </TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {custom.map((env) => (
                        <CustomRow
                          key={env.id}
                          slug={slug}
                          env={env}
                          onDelete={() => remove.mutate(env.id)}
                        />
                      ))}
                    </TableBody>
                  </Table>
                </div>
              )}
            </Section>
          </>
        )}
      </PageBody>
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetContent className="gap-0 data-[side=right]:w-full data-[side=right]:sm:max-w-lg">
          {open ? (
            <NewEnvironmentForm
              slug={slug}
              base={base}
              onClose={() => setOpen(false)}
            />
          ) : null}
        </SheetContent>
      </Sheet>
    </>
  )
}

function CustomRow({
  slug,
  env,
  onDelete,
}: {
  slug: string
  env: Environment
  onDelete: () => void
}) {
  const packages = env.requirements
    .split("\n")
    .filter((l) => l.trim() && !l.trim().startsWith("#"))
  return (
    <TableRow>
      <TableCell>
        <div className="flex flex-col">
          <span className="font-medium">{env.name}</span>
          {env.description ? (
            <span className="text-xs text-muted-foreground">
              {env.description}
            </span>
          ) : null}
        </div>
      </TableCell>
      <TableCell>
        <div className="flex flex-col gap-0.5">
          <StatusDot status={env.status} />
          {env.build_run_id ? (
            <Link
              to={`/p/${slug}/runs/${env.build_run_id}`}
              className="text-[11px] text-primary hover:underline"
            >
              Build log
            </Link>
          ) : null}
        </div>
      </TableCell>
      <TableCell className="text-muted-foreground">
        {env.base_environment ?? "—"}
      </TableCell>
      <TableCell className="max-w-72">
        <div className="flex flex-wrap gap-1">
          {packages.slice(0, 5).map((pkg) => (
            <Badge
              key={pkg}
              variant="outline"
              className="font-mono font-normal"
            >
              {pkg}
            </Badge>
          ))}
          {packages.length > 5 ? (
            <span className="text-xs text-muted-foreground">
              +{packages.length - 5}
            </span>
          ) : null}
        </div>
      </TableCell>
      <TableCell className="text-muted-foreground">
        {timeAgo(env.created_at)}
      </TableCell>
      <TableCell>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label={`Delete ${env.name}`}
          onClick={onDelete}
        >
          <Icon icon={Delete02Icon} />
        </Button>
      </TableCell>
    </TableRow>
  )
}

function NewEnvironmentForm({
  slug,
  base,
  onClose,
}: {
  slug: string
  base: Environment[]
  onClose: () => void
}) {
  const [name, setName] = useState("")
  const [description, setDescription] = useState("")
  const [baseName, setBaseName] = useState(base[0]?.name ?? "py311-sklearn")
  const [format, setFormat] = useState<"pip" | "conda">("pip")
  const [requirements, setRequirements] = useState("")
  const [conda, setConda] = useState(
    "dependencies:\n  - xgboost=2.1.4\n  - pip:\n      - shap\n"
  )
  const create = useMutation({
    mutationFn: () =>
      api.post<Environment>(p(slug, "/environments"), {
        name,
        base: baseName,
        description,
        requirements: format === "pip" ? requirements : "",
        conda_yaml: format === "conda" ? conda : "",
      }),
    onSuccess: (env) => {
      void queryClient.invalidateQueries({ queryKey: qk.environments(slug) })
      toast.success(
        env.status === "ready"
          ? `${env.name} is ready (an identical image already existed).`
          : `Building ${env.name}.`
      )
      onClose()
    },
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    create.mutate()
  }
  return (
    <form onSubmit={submit} className="flex h-full min-h-0 flex-col">
      <SheetHeader className="border-b">
        <SheetTitle>New environment</SheetTitle>
        <SheetDescription>
          Built in the cluster with Kaniko (or on one of your machines) and
          pushed to the registry.
        </SheetDescription>
      </SheetHeader>
      <div className="min-h-0 flex-1 scrollbar-thin overflow-y-auto p-4">
        <FieldGroup>
          <Field>
            <FieldLabel htmlFor="env-name">Name</FieldLabel>
            <Input
              id="env-name"
              required
              pattern="[a-z][a-z0-9-]{1,40}[a-z0-9]"
              placeholder="xgboost-gpu"
              value={name}
              onChange={(e) => setName(e.target.value.toLowerCase())}
            />
          </Field>
          <Field>
            <FieldLabel htmlFor="env-description">Description</FieldLabel>
            <Input
              id="env-description"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </Field>
          <Field>
            <FieldLabel htmlFor="env-base">Base environment</FieldLabel>
            <Select value={baseName} onValueChange={setBaseName}>
              <SelectTrigger id="env-base" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  {base.map((env) => (
                    <SelectItem key={env.id} value={env.name}>
                      {env.name}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
          </Field>
          <Tabs
            value={format}
            onValueChange={(v) => setFormat(v as typeof format)}
          >
            <TabsList>
              <TabsTrigger value="pip">requirements.txt</TabsTrigger>
              <TabsTrigger value="conda">conda.yaml</TabsTrigger>
            </TabsList>
            <TabsContent value="pip" className="pt-2">
              <Field>
                <Textarea
                  aria-label="requirements.txt"
                  rows={10}
                  spellCheck={false}
                  className="bg-code font-mono text-[12px]"
                  placeholder={"xgboost==2.1.4\nshap>=0.46"}
                  value={requirements}
                  onChange={(e) => setRequirements(e.target.value)}
                />
              </Field>
            </TabsContent>
            <TabsContent value="conda" className="pt-2">
              <Field>
                <Textarea
                  aria-label="conda.yaml"
                  rows={10}
                  spellCheck={false}
                  className="bg-code font-mono text-[12px]"
                  value={conda}
                  onChange={(e) => setConda(e.target.value)}
                />
                <FieldDescription>
                  Packages are installed with pip under their PyPI names.
                </FieldDescription>
              </Field>
            </TabsContent>
          </Tabs>
          {create.error ? (
            <FieldError>{create.error.message}</FieldError>
          ) : null}
        </FieldGroup>
      </div>
      <SheetFooter className="flex-row justify-end border-t">
        <Button type="button" variant="outline" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" disabled={create.isPending}>
          {create.isPending ? <Spinner data-icon="inline-start" /> : null}
          Build environment
        </Button>
      </SheetFooter>
    </form>
  )
}
