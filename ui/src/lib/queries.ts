import { queryOptions } from "@tanstack/react-query"

import { api, p } from "@/lib/api"
import { qk } from "@/lib/query"
import type {
  ComputeOverview,
  Dataset,
  DatasetDetail,
  Deployment,
  DeploymentRevision,
  Environment,
  Experiment,
  Lineage,
  Member,
  MlflowRun,
  ModelDetail,
  NotebookServer,
  Page,
  RegisteredModel,
  Run,
  Secret,
  WorkspaceItem,
} from "@/lib/types"

/**
 * Query definitions shared by pages, so each endpoint is fetched and unwrapped the same way everywhere
 * (and TanStack Query de-duplicates requests between components).
 */
export const queries = {
  workspace: (slug: string) =>
    queryOptions({
      queryKey: qk.workspace(slug),
      queryFn: () => api.get<WorkspaceItem[]>(p(slug, "/workspace")),
    }),
  compute: (slug: string) =>
    queryOptions({
      queryKey: qk.compute(slug),
      queryFn: () => api.get<ComputeOverview>(p(slug, "/compute")),
    }),
  servers: (slug: string) =>
    queryOptions({
      queryKey: qk.servers(slug),
      queryFn: () => api.get<NotebookServer[]>(p(slug, "/notebook-servers")),
    }),
  environments: (slug: string) =>
    queryOptions({
      queryKey: qk.environments(slug),
      queryFn: () => api.get<Environment[]>(p(slug, "/environments")),
    }),
  runs: (
    slug: string,
    filters: {
      kind?: string
      status?: string
      q?: string
      limit?: number
      offset?: number
    } = {}
  ) => {
    const params = new URLSearchParams()
    for (const [key, value] of Object.entries(filters)) {
      if (value !== undefined && value !== "") params.set(key, String(value))
    }
    return queryOptions({
      queryKey: qk.runs(slug, filters),
      queryFn: () => api.get<Page<Run>>(p(slug, `/runs?${params.toString()}`)),
    })
  },
  run: (slug: string, id: string) =>
    queryOptions({
      queryKey: qk.run(slug, id),
      queryFn: () => api.get<Run>(p(slug, `/runs/${id}`)),
    }),
  datasets: (slug: string) =>
    queryOptions({
      queryKey: qk.datasets(slug),
      queryFn: () => api.get<Dataset[]>(p(slug, "/datasets")),
    }),
  dataset: (slug: string, name: string) =>
    queryOptions({
      queryKey: qk.dataset(slug, name),
      queryFn: () => api.get<DatasetDetail>(p(slug, `/datasets/${name}`)),
    }),
  lineage: (slug: string, dataset?: string, version?: number) =>
    queryOptions({
      queryKey: [...qk.lineage(slug, dataset), version ?? 0],
      queryFn: () => {
        const params = new URLSearchParams()
        if (dataset) params.set("dataset", dataset)
        if (version) params.set("version", String(version))
        return api.get<Lineage>(p(slug, `/lineage?${params.toString()}`))
      },
    }),
  experiments: (slug: string) =>
    queryOptions({
      queryKey: qk.experiments(slug),
      queryFn: () =>
        api.get<{ experiments: Experiment[]; mlflow_ui: string }>(
          p(slug, "/experiments")
        ),
      retry: false,
    }),
  experimentRuns: (slug: string, id: string) =>
    queryOptions({
      queryKey: qk.experimentRuns(slug, id),
      queryFn: async () =>
        (
          await api.get<{ runs: MlflowRun[] }>(
            p(slug, `/experiments/${id}/runs`)
          )
        ).runs,
    }),
  mlflowRun: (slug: string, runId: string) =>
    queryOptions({
      queryKey: ["mlflowRun", slug, runId],
      queryFn: () => api.get<MlflowRun>(p(slug, `/mlflow-runs/${runId}`)),
      retry: false,
    }),
  models: (slug: string) =>
    queryOptions({
      queryKey: qk.models(slug),
      queryFn: async () =>
        (await api.get<{ models: RegisteredModel[] }>(p(slug, "/models")))
          .models,
      retry: false,
    }),
  model: (slug: string, name: string) =>
    queryOptions({
      queryKey: qk.model(slug, name),
      queryFn: () => api.get<ModelDetail>(p(slug, `/models/${name}`)),
    }),
  deployments: (slug: string) =>
    queryOptions({
      queryKey: qk.deployments(slug),
      queryFn: () => api.get<Deployment[]>(p(slug, "/deployments")),
    }),
  deployment: (slug: string, name: string) =>
    queryOptions({
      queryKey: qk.deployment(slug, name),
      queryFn: () =>
        api.get<{
          deployment: Deployment
          revisions: DeploymentRevision[]
          curl: string
        }>(p(slug, `/deployments/${name}`)),
    }),
  members: (slug: string) =>
    queryOptions({
      queryKey: qk.members(slug),
      queryFn: () => api.get<Member[]>(p(slug, "/members")),
    }),
  secrets: (slug: string) =>
    queryOptions({
      queryKey: qk.secrets(slug),
      queryFn: () => api.get<Secret[]>(p(slug, "/secrets")),
    }),
}
