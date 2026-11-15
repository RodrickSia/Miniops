import { useQuery } from "@tanstack/react-query"
import { useEffect, type ReactNode } from "react"
import { Navigate, useLocation, useNavigate } from "react-router"

import { ApiError, api } from "@/lib/api"
import { qk, queryClient } from "@/lib/query"
import type { Me } from "@/lib/types"
import { Spinner } from "@/components/ui/spinner"

export function useMe() {
  return useQuery({
    queryKey: qk.me,
    queryFn: () => api.get<Me>("/api/auth/me"),
    staleTime: 60_000,
    retry: false,
  })
}

/** Renders children only for signed-in users; everyone else goes to /login?next=... */
export function RequireAuth({ children }: { children: ReactNode }) {
  const me = useMe()
  const location = useLocation()
  const navigate = useNavigate()

  useEffect(() => {
    const onUnauthorized = () => {
      queryClient.clear()
      navigate(
        `/login?next=${encodeURIComponent(location.pathname + location.search)}`,
        { replace: true }
      )
    }
    window.addEventListener("mb:unauthorized", onUnauthorized)
    return () => window.removeEventListener("mb:unauthorized", onUnauthorized)
  }, [navigate, location.pathname, location.search])

  if (me.isPending) {
    return (
      <div className="flex h-svh items-center justify-center text-muted-foreground">
        <Spinner />
      </div>
    )
  }
  if (me.error) {
    if (me.error instanceof ApiError && me.error.status === 401) {
      return (
        <Navigate
          to={`/login?next=${encodeURIComponent(location.pathname + location.search)}`}
          replace
        />
      )
    }
    return (
      <div className="flex h-svh items-center justify-center p-6 text-sm text-destructive">
        Cannot reach the MiniBricks API: {me.error.message}
      </div>
    )
  }
  return <>{children}</>
}

export async function logout() {
  await api.post("/api/auth/logout")
  queryClient.clear()
  window.location.assign("/login")
}

const LAST_PROJECT = "mb-last-project"
export const rememberProject = (slug: string) =>
  localStorage.setItem(LAST_PROJECT, slug)
export const lastProject = () => localStorage.getItem(LAST_PROJECT)
