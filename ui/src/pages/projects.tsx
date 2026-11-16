import { useMutation, useQuery } from "@tanstack/react-query"
import { useState, type FormEvent } from "react"
import { Link, useNavigate, useSearchParams } from "react-router"
import { Add01Icon, Folder01Icon } from "@hugeicons/core-free-icons"

import { Icon } from "@/components/app/icon"
import { PageBody, PageHeader } from "@/components/app/page"
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/app/states"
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
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  Field,
  FieldError,
  FieldGroup,
  FieldLabel,
} from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Spinner } from "@/components/ui/spinner"
import { Textarea } from "@/components/ui/textarea"
import { api } from "@/lib/api"
import { timeAgo } from "@/lib/format"
import { qk, queryClient } from "@/lib/query"
import type { Project } from "@/lib/types"

export default function ProjectsPage() {
  const [params, setParams] = useSearchParams()
  const projects = useQuery({
    queryKey: qk.projects,
    queryFn: () => api.get<Project[]>("/api/projects"),
  })
  const open = params.get("new") === "1"
  const setOpen = (value: boolean) =>
    setParams(value ? { new: "1" } : {}, { replace: true })

  return (
    <>
      <PageHeader
        title="Projects"
        description="A project holds its own notebooks, data, compute, models and endpoints. Members of one project cannot see another."
        actions={
          <Button onClick={() => setOpen(true)}>
            <Icon icon={Add01Icon} data-icon="inline-start" />
            New project
          </Button>
        }
      />
      <PageBody>
        {projects.isPending ? (
          <LoadingRows rows={3} />
        ) : projects.error ? (
          <ErrorBlock error={projects.error} />
        ) : projects.data.length === 0 ? (
          <EmptyBlock
            icon={Folder01Icon}
            title="No projects yet"
            description="Create a project to start building."
          >
            <Button onClick={() => setOpen(true)}>New project</Button>
          </EmptyBlock>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {projects.data.map((project) => (
              <Link
                key={project.id}
                to={`/p/${project.slug}`}
                className="group rounded-xl outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
              >
                <Card className="h-full transition-colors group-hover:border-ring/50">
                  <CardHeader>
                    <div className="flex items-center gap-2.5">
                      <span className="flex size-8 items-center justify-center rounded-md bg-accent text-sm font-semibold text-accent-foreground uppercase">
                        {project.name.slice(0, 1)}
                      </span>
                      <div className="flex min-w-0 flex-col">
                        <CardTitle className="truncate">
                          {project.name}
                        </CardTitle>
                        <span className="font-mono text-[11px] text-muted-foreground">
                          {project.slug}
                        </span>
                      </div>
                    </div>
                    <CardDescription className="line-clamp-2 min-h-8">
                      {project.description || "No description."}
                    </CardDescription>
                  </CardHeader>
                  <CardFooter className="justify-between text-xs text-muted-foreground">
                    <span>Created {timeAgo(project.created_at)}</span>
                    <Badge
                      variant={
                        project.role === "admin" ? "secondary" : "outline"
                      }
                    >
                      {project.role}
                    </Badge>
                  </CardFooter>
                </Card>
              </Link>
            ))}
          </div>
        )}
      </PageBody>
      <NewProjectDialog open={open} onOpenChange={setOpen} />
    </>
  )
}

function NewProjectDialog({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const navigate = useNavigate()
  const [name, setName] = useState("")
  const [description, setDescription] = useState("")
  const create = useMutation({
    mutationFn: () => api.post<Project>("/api/projects", { name, description }),
    onSuccess: async (project) => {
      await queryClient.invalidateQueries({ queryKey: qk.projects })
      await queryClient.invalidateQueries({ queryKey: qk.me })
      onOpenChange(false)
      navigate(`/p/${project.slug}`)
    },
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    create.mutate()
  }
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <form onSubmit={submit} className="flex flex-col gap-5">
          <DialogHeader>
            <DialogTitle>New project</DialogTitle>
            <DialogDescription>
              You become its admin and can invite others afterwards.
            </DialogDescription>
          </DialogHeader>
          <FieldGroup>
            <Field data-invalid={create.isError || undefined}>
              <FieldLabel htmlFor="project-name">Name</FieldLabel>
              <Input
                id="project-name"
                autoFocus
                required
                minLength={2}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Churn prediction"
              />
              {create.error ? (
                <FieldError>{create.error.message}</FieldError>
              ) : null}
            </Field>
            <Field>
              <FieldLabel htmlFor="project-description">Description</FieldLabel>
              <Textarea
                id="project-description"
                rows={3}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </Field>
          </FieldGroup>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={create.isPending}>
              {create.isPending ? <Spinner data-icon="inline-start" /> : null}
              Create project
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
