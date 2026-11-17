import { useCallback, useEffect, useRef, useState } from "react"

import { ApiError, api, p } from "@/lib/api"
import type { WorkspaceItemDetail } from "@/lib/types"
import { toContent, type NotebookState } from "@/notebook/model"

export type SaveState = "saved" | "dirty" | "saving" | "conflict" | "error"

const DEBOUNCE_MS = 1500
const RETRY_MS = 5000

/**
 * Debounced autosave with optimistic concurrency: every save sends the revision it was based on, and the
 * API answers 409 when someone else saved in between. The page then offers reload or overwrite.
 */
export function useAutosave(
  slug: string,
  itemId: string,
  initialRevision: number,
  state: NotebookState
) {
  const [status, setStatus] = useState<
    "idle" | "saving" | "conflict" | "error"
  >("idle")
  const [savedVersion, setSavedVersion] = useState(state.version)
  const revision = useRef(initialRevision)
  const savedRef = useRef(state.version)
  const latest = useRef(state)
  const inFlight = useRef(false)
  const url = p(slug, `/workspace/${itemId}`)

  useEffect(() => {
    latest.current = state
  })

  const save = useCallback(
    async (overwrite = false) => {
      const snapshot = latest.current
      if (inFlight.current) return
      if (!overwrite && snapshot.version === savedRef.current) return
      inFlight.current = true
      setStatus("saving")
      try {
        const out = await api.patch<WorkspaceItemDetail>(url, {
          content: toContent(snapshot),
          revision: overwrite ? null : revision.current,
        })
        revision.current = out.revision
        savedRef.current = snapshot.version
        setSavedVersion(snapshot.version)
        setStatus("idle")
      } catch (error) {
        setStatus(
          error instanceof ApiError && error.status === 409
            ? "conflict"
            : "error"
        )
      } finally {
        inFlight.current = false
      }
    },
    [url]
  )

  // save 1.5 s after the last change; retry failed saves every 5 s
  useEffect(() => {
    if (
      state.version === savedVersion ||
      status === "conflict" ||
      status === "saving"
    )
      return
    const timer = window.setTimeout(
      () => void save(),
      status === "error" ? RETRY_MS : DEBOUNCE_MS
    )
    return () => window.clearTimeout(timer)
  }, [state.version, savedVersion, status, save])

  // flush when leaving the page, and warn before closing a tab with unsaved work
  useEffect(() => {
    const flush = () => {
      if (latest.current.version === savedRef.current) return
      savedRef.current = latest.current.version
      void fetch(url, {
        method: "PATCH",
        keepalive: true,
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          content: toContent(latest.current),
          revision: revision.current,
        }),
      })
    }
    const beforeUnload = (event: BeforeUnloadEvent) => {
      if (latest.current.version !== savedRef.current) {
        flush()
        event.preventDefault()
      }
    }
    window.addEventListener("beforeunload", beforeUnload)
    return () => {
      window.removeEventListener("beforeunload", beforeUnload)
      flush()
    }
  }, [url])

  const saveState: SaveState =
    status === "conflict"
      ? "conflict"
      : status === "saving"
        ? "saving"
        : status === "error"
          ? "error"
          : state.version !== savedVersion
            ? "dirty"
            : "saved"
  return { saveState, save }
}
