import { createBrowserRouter, Navigate } from "react-router"

import { AppShell } from "@/app/shell"
import { ProjectLayout } from "@/app/project-layout"
import { RouteError } from "@/app/route-error"
import { lastProject, RequireAuth } from "@/lib/auth"

/** Pages are code-split: the notebook editor (CodeMirror) and charts load only when visited. */
const page =
  (load: () => Promise<{ default: React.ComponentType }>) => async () => ({
    Component: (await load()).default,
  })

function Home() {
  const slug = lastProject()
  return <Navigate to={slug ? `/p/${slug}` : "/projects"} replace />
}

export const router = createBrowserRouter([
  { path: "/login", lazy: page(() => import("@/pages/auth/login")) },
  { path: "/signup", lazy: page(() => import("@/pages/auth/signup")) },
  {
    path: "/",
    element: (
      <RequireAuth>
        <AppShell />
      </RequireAuth>
    ),
    errorElement: <RouteError />,
    children: [
      { index: true, element: <Home /> },
      { path: "projects", lazy: page(() => import("@/pages/projects")) },
      { path: "settings/tokens", lazy: page(() => import("@/pages/tokens")) },
      {
        path: "p/:slug",
        element: <ProjectLayout />,
        errorElement: <RouteError />,
        children: [
          { index: true, lazy: page(() => import("@/pages/overview")) },
          { path: "workspace", lazy: page(() => import("@/pages/workspace")) },
          {
            path: "notebooks/:itemId",
            lazy: page(() => import("@/pages/notebook")),
          },
          { path: "compute", lazy: page(() => import("@/pages/compute")) },
          { path: "jobs", lazy: page(() => import("@/pages/jobs")) },
          { path: "runs/:runId", lazy: page(() => import("@/pages/run")) },
          {
            path: "experiments",
            lazy: page(() => import("@/pages/experiments")),
          },
          {
            path: "experiments/:experimentId",
            lazy: page(() => import("@/pages/experiment")),
          },
          { path: "data", lazy: page(() => import("@/pages/datasets")) },
          { path: "data/:name", lazy: page(() => import("@/pages/dataset")) },
          { path: "models", lazy: page(() => import("@/pages/models")) },
          { path: "models/:name", lazy: page(() => import("@/pages/model")) },
          { path: "serving", lazy: page(() => import("@/pages/serving")) },
          {
            path: "serving/:name",
            lazy: page(() => import("@/pages/endpoint")),
          },
          {
            path: "environments",
            lazy: page(() => import("@/pages/environments")),
          },
          {
            path: "monitoring",
            lazy: page(() => import("@/pages/monitoring")),
          },
          { path: "settings", lazy: page(() => import("@/pages/settings")) },
        ],
      },
      { path: "*", lazy: page(() => import("@/pages/not-found")) },
    ],
  },
])
