import { useEffect } from "react"
import { isRouteErrorResponse, Link, useRouteError } from "react-router"

import { Button } from "@/components/ui/button"
import { isStaleBuildError, reloadForNewBuild } from "@/lib/stale-build"

export function RouteError() {
  const error = useRouteError()
  const stale = isStaleBuildError(error)
  useEffect(() => {
    if (stale) reloadForNewBuild()
  }, [stale])

  if (stale) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 p-10 text-center">
        <h1 className="text-lg font-semibold">MiniBricks was updated</h1>
        <p className="max-w-lg text-sm text-muted-foreground">
          This page needs the new version, which is loading now.
        </p>
        <Button variant="outline" onClick={() => window.location.reload()}>
          Reload
        </Button>
      </div>
    )
  }
  const message = isRouteErrorResponse(error)
    ? `${error.status} ${error.statusText}`
    : error instanceof Error
      ? error.message
      : "Unknown error"
  return (
    <div className="flex h-full flex-col items-center justify-center gap-3 p-10 text-center">
      <h1 className="text-lg font-semibold">This page crashed</h1>
      <p className="max-w-lg text-sm text-muted-foreground">{message}</p>
      <Button asChild variant="outline">
        <Link to="/">Back to MiniBricks</Link>
      </Button>
    </div>
  )
}
