import { useQuery } from "@tanstack/react-query"
import { useEffect } from "react"
import { useNavigate, useParams } from "react-router"
import {
  CpuIcon,
  CubeIcon,
  Database01Icon,
  Folder01Icon,
  Notebook01Icon,
  Rocket01Icon,
  TestTube01Icon,
  WorkflowSquare10Icon,
} from "@hugeicons/core-free-icons"

import { Icon } from "@/components/app/icon"
import { StatusDot } from "@/components/app/status"
import {
  Command,
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
  CommandShortcut,
} from "@/components/ui/command"
import { api } from "@/lib/api"
import { queries } from "@/lib/queries"
import { qk } from "@/lib/query"
import type { Project } from "@/lib/types"

/** ⌘K: jump to any page, notebook, dataset, model, endpoint or recent run of the current project. */
export function CommandMenu({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const navigate = useNavigate()
  const { slug } = useParams()

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() === "k" && (event.metaKey || event.ctrlKey)) {
        event.preventDefault()
        onOpenChange(!open)
      }
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [open, onOpenChange])

  const enabled = open && Boolean(slug)
  const projects = useQuery({
    queryKey: qk.projects,
    queryFn: () => api.get<Project[]>("/api/projects"),
    enabled: open,
  })
  const items = useQuery({ ...queries.workspace(slug ?? ""), enabled })
  const datasets = useQuery({ ...queries.datasets(slug ?? ""), enabled })
  const models = useQuery({ ...queries.models(slug ?? ""), enabled })
  const endpoints = useQuery({ ...queries.deployments(slug ?? ""), enabled })
  const runs = useQuery({
    ...queries.runs(slug ?? "", { kind: "job", limit: 8 }),
    enabled,
  })

  const go = (to: string) => {
    onOpenChange(false)
    navigate(to)
  }
  const base = `/p/${slug}`

  return (
    <CommandDialog
      open={open}
      onOpenChange={onOpenChange}
      title="Search"
      description="Search MiniBricks"
    >
      <Command>
        <CommandInput placeholder="Search notebooks, datasets, models, runs…" />
        <CommandList>
          <CommandEmpty>No results.</CommandEmpty>
          {slug ? (
            <>
              <CommandGroup heading="Notebooks">
                {(items.data ?? [])
                  .filter((item) => item.type === "notebook")
                  .map((item) => (
                    <CommandItem
                      key={item.id}
                      value={`notebook ${item.name}`}
                      onSelect={() => go(`${base}/notebooks/${item.id}`)}
                    >
                      <Icon icon={Notebook01Icon} />
                      {item.name}
                    </CommandItem>
                  ))}
              </CommandGroup>
              <CommandGroup heading="Data and models">
                {(datasets.data ?? []).map((ds) => (
                  <CommandItem
                    key={ds.id}
                    value={`dataset ${ds.name}`}
                    onSelect={() => go(`${base}/data/${ds.name}`)}
                  >
                    <Icon icon={Database01Icon} />
                    {ds.name}
                    <CommandShortcut>
                      v{ds.latest?.version ?? 0}
                    </CommandShortcut>
                  </CommandItem>
                ))}
                {(models.data ?? []).map((m) => (
                  <CommandItem
                    key={m.full_name}
                    value={`model ${m.name}`}
                    onSelect={() => go(`${base}/models/${m.name}`)}
                  >
                    <Icon icon={CubeIcon} />
                    {m.name}
                    <CommandShortcut>
                      v{m.latest_version ?? "–"}
                    </CommandShortcut>
                  </CommandItem>
                ))}
              </CommandGroup>
              <CommandGroup heading="Endpoints">
                {(endpoints.data ?? []).map((endpoint) => (
                  <CommandItem
                    key={endpoint.id}
                    value={`endpoint ${endpoint.name} ${endpoint.model_name}`}
                    onSelect={() => go(`${base}/serving/${endpoint.name}`)}
                  >
                    <Icon icon={Rocket01Icon} />
                    <span className="flex-1 truncate">{endpoint.name}</span>
                    <StatusDot status={endpoint.status} />
                  </CommandItem>
                ))}
              </CommandGroup>
              <CommandGroup heading="Recent runs">
                {(runs.data?.items ?? []).map((run) => (
                  <CommandItem
                    key={run.id}
                    value={`run ${run.name} ${run.id}`}
                    onSelect={() => go(`${base}/runs/${run.id}`)}
                  >
                    <Icon icon={WorkflowSquare10Icon} />
                    <span className="flex-1 truncate">{run.name}</span>
                    <StatusDot status={run.status} />
                  </CommandItem>
                ))}
              </CommandGroup>
              <CommandSeparator />
              <CommandGroup heading="Go to">
                <CommandItem onSelect={() => go(`${base}/workspace`)}>
                  <Icon icon={Folder01Icon} />
                  Workspace
                </CommandItem>
                <CommandItem onSelect={() => go(`${base}/compute`)}>
                  <Icon icon={CpuIcon} />
                  Compute
                </CommandItem>
                <CommandItem onSelect={() => go(`${base}/experiments`)}>
                  <Icon icon={TestTube01Icon} />
                  Experiments
                </CommandItem>
                <CommandItem onSelect={() => go(`${base}/serving`)}>
                  <Icon icon={Rocket01Icon} />
                  Serving
                </CommandItem>
              </CommandGroup>
            </>
          ) : null}
          <CommandGroup heading="Projects">
            {(projects.data ?? []).map((project) => (
              <CommandItem
                key={project.id}
                value={`project ${project.name} ${project.slug}`}
                onSelect={() => go(`/p/${project.slug}`)}
              >
                <Icon icon={Folder01Icon} />
                {project.name}
              </CommandItem>
            ))}
          </CommandGroup>
        </CommandList>
      </Command>
    </CommandDialog>
  )
}
