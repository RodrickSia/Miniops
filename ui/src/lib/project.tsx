import { createContext, useContext } from "react"

import type { Project } from "@/lib/types"

export const ProjectContext = createContext<Project | null>(null)

/** The project of the current /p/:slug route. */
export function useProject(): Project {
  const project = useContext(ProjectContext)
  if (!project)
    throw new Error("useProject must be used inside a project route")
  return project
}

export function useOptionalProject(): Project | null {
  return useContext(ProjectContext)
}
