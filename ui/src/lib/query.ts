import { QueryClient } from "@tanstack/react-query"

import { ApiError } from "@/lib/api"

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      retry: (count, error) =>
        error instanceof ApiError && error.status >= 500 && count < 2,
      refetchOnWindowFocus: true,
    },
    mutations: { retry: false },
  },
})

/** Query keys in one place so mutations invalidate the right lists. */
export const qk = {
  me: ["me"] as const,
  projects: ["projects"] as const,
  project: (slug: string) => ["project", slug] as const,
  runs: (slug: string, filters?: object) =>
    ["runs", slug, filters ?? {}] as const,
  run: (slug: string, id: string) => ["run", slug, id] as const,
  compute: (slug: string) => ["compute", slug] as const,
  servers: (slug: string) => ["servers", slug] as const,
  environments: (slug: string) => ["environments", slug] as const,
  workspace: (slug: string) => ["workspace", slug] as const,
  item: (slug: string, id: string) => ["item", slug, id] as const,
  datasets: (slug: string) => ["datasets", slug] as const,
  dataset: (slug: string, name: string) => ["dataset", slug, name] as const,
  experiments: (slug: string) => ["experiments", slug] as const,
  experimentRuns: (slug: string, id: string) =>
    ["experimentRuns", slug, id] as const,
  models: (slug: string) => ["models", slug] as const,
  model: (slug: string, name: string) => ["model", slug, name] as const,
  deployments: (slug: string) => ["deployments", slug] as const,
  deployment: (slug: string, name: string) =>
    ["deployment", slug, name] as const,
  members: (slug: string) => ["members", slug] as const,
  secrets: (slug: string) => ["secrets", slug] as const,
  lineage: (slug: string, dataset?: string) =>
    ["lineage", slug, dataset ?? ""] as const,
  tokens: ["tokens"] as const,
}
