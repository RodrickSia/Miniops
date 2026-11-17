import { useEffect, useMemo, useState } from "react"

import { KernelConnection, type KernelStatus } from "@/notebook/kernel"

interface KernelState {
  connection: KernelConnection | null
  status: KernelStatus
  error: string | null
}

/**
 * The kernel for one notebook on a running notebook server. A new connection object is made whenever
 * (server, notebook, running) changes; its status arrives through a subscription.
 */
export function useKernel(
  slug: string,
  serverId: string | null,
  running: boolean,
  notebookId: string
) {
  const connection = useMemo(
    () =>
      serverId && running
        ? new KernelConnection(
            `/api/projects/${slug}/notebook-servers/${serverId}/proxy`,
            `${notebookId}.ipynb`
          )
        : null,
    [slug, serverId, running, notebookId]
  )
  const [state, setState] = useState<KernelState>({
    connection: null,
    status: "disconnected",
    error: null,
  })

  useEffect(() => {
    if (!connection) return
    const unsubscribe = connection.onStatus((status) =>
      setState((prev) => ({
        connection,
        status,
        error: prev.connection === connection ? prev.error : null,
      }))
    )
    connection.connect().catch((err: unknown) =>
      setState({
        connection,
        status: "disconnected",
        error: err instanceof Error ? err.message : String(err),
      })
    )
    return () => {
      unsubscribe()
      connection.dispose()
    }
  }, [connection])

  // state left over from an earlier connection does not describe this one
  const current = connection !== null && state.connection === connection
  return {
    kernel: connection,
    status: current ? state.status : ("disconnected" as KernelStatus),
    error: current ? state.error : null,
  }
}
