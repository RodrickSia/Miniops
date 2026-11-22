import { useQuery } from "@tanstack/react-query"
import { useEffect } from "react"
import { Outlet, useParams } from "react-router"

import { ErrorBlock } from "@/components/app/states"
import { Spinner } from "@/components/ui/spinner"
import { api, p } from "@/lib/api"
import { rememberProject } from "@/lib/auth"
import { ProjectContext } from "@/lib/project"
import { qk } from "@/lib/query"
import type { Project } from "@/lib/types"

export function ProjectLayout() {
  const { slug = "" } = useParams()
  const project = useQuery({
    queryKey: qk.project(slug),
    queryFn: () => api.get<Project>(p(slug)),
  })

  useEffect(() => {
    if (project.data) rememberProject(project.data.slug)
  }, [project.data])

  if (project.isPending) {
    return (
      <div className="flex h-full items-center justify-center text-muted-foreground">
        <Spinner />
      </div>
    )
  }
  if (project.error) {
    return (
      <div className="p-6">
        <ErrorBlock
          error={project.error}
          title="This project is not available"
        />
      </div>
    )
  }
  return (
    <ProjectContext.Provider value={project.data}>
      <Outlet />
    </ProjectContext.Provider>
  )
}
