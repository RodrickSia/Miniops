import { useMutation, useQuery } from "@tanstack/react-query"
import {
  useCallback,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from "react"
import { Link, useParams } from "react-router"
import { toast } from "sonner"
import {
  ArrowDown01Icon,
  Download04Icon,
  EraserIcon,
  KeyboardIcon,
  MoreHorizontalIcon,
  Notebook01Icon,
  PlayIcon,
  RefreshIcon,
  SquareIcon,
} from "@hugeicons/core-free-icons"

import { Icon } from "@/components/app/icon"
import { ErrorBlock } from "@/components/app/states"
import { StartServerDialog } from "@/components/app/start-server-dialog"
import {
  Alert,
  AlertAction,
  AlertDescription,
  AlertTitle,
} from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { ButtonGroup } from "@/components/ui/button-group"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { useMe } from "@/lib/auth"
import { api, p } from "@/lib/api"
import { useProject } from "@/lib/project"
import { qk, queryClient } from "@/lib/query"
import type {
  NotebookServer,
  WorkspaceItem,
  WorkspaceItemDetail,
} from "@/lib/types"
import { Cell, InsertBar, type CellActions } from "@/notebook/cell"
import { fromContent, reducer, type CellType } from "@/notebook/model"
import {
  ComputePicker,
  SaveIndicator,
  ShortcutsDialog,
} from "@/notebook/toolbar"
import { useAutosave } from "@/notebook/use-autosave"
import { useKernel } from "@/notebook/use-kernel"

const ACTIVE = new Set(["queued", "scheduled", "running"])

export default function NotebookPage() {
  const { itemId = "" } = useParams()
  const { slug } = useProject()
  const [reloadKey, setReloadKey] = useState(0)
  const item = useQuery({
    queryKey: qk.item(slug, itemId),
    queryFn: () =>
      api.get<WorkspaceItemDetail>(p(slug, `/workspace/${itemId}`)),
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  })
  if (item.isPending) return <NotebookSkeleton />
  if (item.error) {
    return (
      <div className="p-6">
        <ErrorBlock
          error={item.error}
          title="This notebook could not be opened"
        />
      </div>
    )
  }
  if (item.data.type !== "notebook") {
    return (
      <div className="p-6">
        <ErrorBlock error="This workspace item is a folder." />
      </div>
    )
  }
  const reload = async () => {
    await queryClient.invalidateQueries({ queryKey: qk.item(slug, itemId) })
    setReloadKey((k) => k + 1)
  }
  return (
    <NotebookEditor
      key={`${item.data.id}-${reloadKey}`}
      slug={slug}
      item={item.data}
      onReload={reload}
    />
  )
}

function NotebookSkeleton() {
  return (
    <div className="flex h-full flex-col">
      <div className="flex h-12 items-center gap-3 border-b px-4">
        <Skeleton className="h-5 w-56" />
        <Skeleton className="ml-auto h-7 w-40" />
      </div>
      <div className="mx-auto flex w-full max-w-5xl flex-col gap-4 px-6 py-6">
        <Skeleton className="h-24 w-full" />
        <Skeleton className="h-40 w-full" />
        <Skeleton className="h-24 w-full" />
      </div>
    </div>
  )
}

function NotebookEditor({
  slug,
  item,
  onReload,
}: {
  slug: string
  item: WorkspaceItemDetail
  onReload: () => void
}) {
  const [state, dispatch] = useReducer(reducer, item.content, fromContent)
  const { saveState, save } = useAutosave(slug, item.id, item.revision, state)
  const [attachedId, setAttachedId] = useState<string | null>(
    item.attached_server_id
  )
  const [startOpen, setStartOpen] = useState(false)
  const [shortcutsOpen, setShortcutsOpen] = useState(false)
  const me = useMe()

  const servers = useQuery({
    queryKey: qk.servers(slug),
    queryFn: () => api.get<NotebookServer[]>(p(slug, "/notebook-servers")),
    refetchInterval: (query) => {
      const list = query.state.data ?? []
      return list.some((s) => s.status === "queued" || s.status === "scheduled")
        ? 2500
        : 15_000
    },
  })
  const attached = servers.data?.find((s) => s.id === attachedId) ?? null
  const running = attached?.status === "running"
  const {
    kernel,
    status: kernelStatus,
    error: kernelError,
  } = useKernel(slug, attachedId, running, item.id)

  const attach = useMutation({
    mutationFn: (serverId: string | null) =>
      api.patch(p(slug, `/workspace/${item.id}`), {
        attached_server_id: serverId,
        attach: true,
      }),
    onMutate: (serverId) => setAttachedId(serverId),
  })
  const stop = useMutation({
    mutationFn: (serverId: string) =>
      api.post(p(slug, `/notebook-servers/${serverId}/stop`)),
    onSuccess: () => {
      toast.success("The server is stopping.")
      void queryClient.invalidateQueries({ queryKey: qk.servers(slug) })
    },
    onError: (error) => toast.error(error.message),
  })

  // Attach to my running server automatically, like reopening a notebook on the last cluster.
  const mine = servers.data?.find(
    (s) => ACTIVE.has(s.status) && s.owner === me.data?.username
  )
  const autoAttached = useRef(false)
  useEffect(() => {
    if (autoAttached.current || attachedId || !mine) return
    autoAttached.current = true
    attach.mutate(mine.id)
  }, [attachedId, mine, attach])

  // Latest values for stable callbacks and the global key handler.
  const stateRef = useRef(state)
  const kernelRef = useRef(kernel)
  const kernelStatusRef = useRef(kernelStatus)
  useEffect(() => {
    stateRef.current = state
    kernelRef.current = kernel
    kernelStatusRef.current = kernelStatus
  })

  // Cells still running when the kernel goes away can never finish.
  useEffect(() => {
    if (kernelStatus === "disconnected" || kernelStatus === "dead")
      dispatch({ type: "abortAll" })
  }, [kernelStatus])

  const execute = useCallback((id: string) => {
    const cell = stateRef.current.cells.find((c) => c.id === id)
    if (!cell || cell.type !== "code" || !cell.source.trim()) return true
    const k = kernelRef.current
    const ks = kernelStatusRef.current
    if (!k || ks === "disconnected" || ks === "dead") {
      toast("Attach this notebook to a running server to run cells.", {
        id: "no-kernel",
        action: { label: "Start server", onClick: () => setStartOpen(true) },
      })
      return false
    }
    dispatch({ type: "queue", id })
    k.execute(cell.source, {
      onStart: (n) => dispatch({ type: "start", id, executionCount: n }),
      onOutput: (output) =>
        dispatch({ type: "output", id, output: output as never }),
      onClear: (wait) => dispatch({ type: "clear", id, wait }),
      onDone: (r) =>
        dispatch({
          type: "done",
          id,
          executionCount: r.executionCount,
          aborted: r.status === "aborted",
        }),
    })
    return true
  }, [])

  const actions = useMemo<CellActions>(() => {
    const enterEdit = (id: string) => {
      const cell = stateRef.current.cells.find((c) => c.id === id)
      if (cell?.type === "markdown")
        dispatch({ type: "editMarkdown", id, editing: true })
      dispatch({ type: "select", id, mode: "edit" })
    }
    return {
      select: (id, mode = "command") => dispatch({ type: "select", id, mode }),
      run: (id, mode) => {
        const st = stateRef.current
        const index = st.cells.findIndex((c) => c.id === id)
        const cell = st.cells[index]
        if (!cell) return
        if (cell.type === "markdown") {
          if (cell.source.trim())
            dispatch({ type: "editMarkdown", id, editing: false })
        } else if (!execute(id)) {
          return
        }
        if (mode === "advance") {
          const next = st.cells[index + 1]
          if (next) dispatch({ type: "select", id: next.id, mode: "command" })
          else
            dispatch({
              type: "insert",
              at: id,
              where: "below",
              cellType: "code",
            })
        } else if (mode === "insert") {
          dispatch({ type: "insert", at: id, where: "below", cellType: "code" })
        } else if (cell.type === "markdown") {
          dispatch({ type: "mode", mode: "command" })
        }
      },
      change: (id, source) => dispatch({ type: "source", id, source }),
      insert: (id, where, cellType: CellType) =>
        dispatch({ type: "insert", at: id, where, cellType }),
      remove: (id) => dispatch({ type: "delete", id }),
      move: (id, delta) => dispatch({ type: "move", id, delta }),
      changeType: (id, cellType) =>
        dispatch({ type: "changeType", id, cellType }),
      toggleOutput: (id) => dispatch({ type: "toggleOutput", id }),
      clearOutput: (id) => dispatch({ type: "clearOutputs", id }),
      editMarkdown: (id, editing) =>
        editing
          ? enterEdit(id)
          : dispatch({ type: "editMarkdown", id, editing }),
      interrupt: () => void kernelRef.current?.interrupt(),
      escape: (id) => {
        const cell = stateRef.current.cells.find((c) => c.id === id)
        if (cell?.type === "markdown" && cell.source.trim())
          dispatch({ type: "editMarkdown", id, editing: false })
        dispatch({ type: "mode", mode: "command" })
      },
      navigate: (id, direction) => {
        const cells = stateRef.current.cells
        const index = cells.findIndex((c) => c.id === id)
        const target = cells[index + direction]
        if (target) enterEdit(target.id)
      },
      save: () => void save(),
      complete: async (code, pos) =>
        kernelRef.current ? kernelRef.current.complete(code, pos) : null,
    }
  }, [execute, save])

  const runAll = useCallback(
    (from: "all" | "above" | "below" = "all") => {
      const st = stateRef.current
      const index = st.cells.findIndex((c) => c.id === st.selected)
      const cells =
        from === "all"
          ? st.cells
          : from === "above"
            ? st.cells.slice(0, Math.max(0, index))
            : st.cells.slice(Math.max(0, index))
      for (const cell of cells) {
        if (cell.type === "markdown") continue
        if (!execute(cell.id)) return
      }
    },
    [execute]
  )

  const restart = useCallback(
    async (thenRunAll = false) => {
      const k = kernelRef.current
      if (!k) return
      dispatch({ type: "abortAll" })
      try {
        await k.restart()
        toast.success("Kernel restarted.")
        if (thenRunAll) window.setTimeout(() => runAll("all"), 800)
      } catch (error) {
        toast.error(error instanceof Error ? error.message : "Restart failed")
      }
    },
    [runAll]
  )

  // Command-mode keys (Jupyter-style). Ignored while typing in an editor, input or dialog.
  const pendingKey = useRef<{ key: string; at: number } | null>(null)
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "s") {
        event.preventDefault()
        void save()
        return
      }
      const st = stateRef.current
      if (st.mode !== "command" || !st.selected) return
      const target = event.target as HTMLElement | null
      if (
        target?.closest(
          "input, textarea, select, [contenteditable='true'], [role='dialog'], [role='menu'], [role='listbox']"
        )
      )
        return
      const id = st.selected
      const index = st.cells.findIndex((c) => c.id === id)
      const doubled = (key: string) => {
        const now = Date.now()
        const hit =
          pendingKey.current?.key === key && now - pendingKey.current.at < 600
        pendingKey.current = hit ? null : { key, at: now }
        return hit
      }
      const select = (offset: number) => {
        const next = st.cells[index + offset]
        if (next) dispatch({ type: "select", id: next.id, mode: "command" })
      }
      if (event.key === "Enter") {
        event.preventDefault()
        if (event.shiftKey) actions.run(id, "advance")
        else if (event.metaKey || event.ctrlKey) actions.run(id, "stay")
        else if (event.altKey) actions.run(id, "insert")
        else actions.editMarkdown(id, true)
        return
      }
      if (event.metaKey || event.ctrlKey || event.altKey) return
      switch (event.key) {
        case "ArrowUp":
        case "k":
          event.preventDefault()
          select(-1)
          break
        case "ArrowDown":
        case "j":
          event.preventDefault()
          select(1)
          break
        case "a":
          dispatch({ type: "insert", at: id, where: "above", cellType: "code" })
          break
        case "b":
          dispatch({ type: "insert", at: id, where: "below", cellType: "code" })
          break
        case "m":
          dispatch({ type: "changeType", id, cellType: "markdown" })
          break
        case "y":
          dispatch({ type: "changeType", id, cellType: "code" })
          break
        case "d":
          if (doubled("d")) dispatch({ type: "delete", id })
          break
        case "i":
          if (doubled("i")) void kernelRef.current?.interrupt()
          break
        case "?":
          setShortcutsOpen(true)
          break
      }
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [actions, save])

  // Leaving edit mode: take focus out of the editor so command keys work; keep the selection in view.
  const scroller = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (state.mode === "command") {
      const active = document.activeElement as HTMLElement | null
      if (active?.closest(".cm-editor")) {
        active.blur()
        scroller.current?.focus({ preventScroll: true })
      }
    }
    if (state.selected) {
      document
        .querySelector(`[data-cell-id="${state.selected}"]`)
        ?.scrollIntoView({ block: "nearest" })
    }
  }, [state.mode, state.selected])

  const base = attachedId
    ? `/api/projects/${slug}/notebook-servers/${attachedId}/proxy`
    : null
  const anyRunning = state.cells.some((c) => c.run !== "idle")

  return (
    <div className="flex h-full min-h-0 flex-col bg-surface">
      <NotebookHeader
        slug={slug}
        item={item}
        saveState={saveState}
        onSave={() => void save()}
        actions={
          <>
            <ButtonGroup>
              <Button
                onClick={() => runAll("all")}
                disabled={anyRunning && kernelStatus === "busy"}
              >
                <Icon icon={PlayIcon} data-icon="inline-start" />
                Run all
              </Button>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    size="icon"
                    aria-label="More run options"
                    className="border-l border-primary-foreground/20"
                  >
                    <Icon icon={ArrowDown01Icon} />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-56">
                  <DropdownMenuGroup>
                    <DropdownMenuItem onSelect={() => runAll("above")}>
                      Run all above
                    </DropdownMenuItem>
                    <DropdownMenuItem onSelect={() => runAll("below")}>
                      Run selected and below
                    </DropdownMenuItem>
                  </DropdownMenuGroup>
                  <DropdownMenuSeparator />
                  <DropdownMenuGroup>
                    <DropdownMenuItem
                      onSelect={() => void kernel?.interrupt()}
                      disabled={!kernel}
                    >
                      <Icon icon={SquareIcon} />
                      Interrupt
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      onSelect={() => void restart()}
                      disabled={!kernel}
                    >
                      <Icon icon={RefreshIcon} />
                      Restart kernel
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      onSelect={() => void restart(true)}
                      disabled={!kernel}
                    >
                      <Icon icon={RefreshIcon} />
                      Restart and run all
                    </DropdownMenuItem>
                  </DropdownMenuGroup>
                  <DropdownMenuSeparator />
                  <DropdownMenuGroup>
                    <DropdownMenuItem
                      onSelect={() => dispatch({ type: "clearOutputs" })}
                    >
                      <Icon icon={EraserIcon} />
                      Clear all outputs
                    </DropdownMenuItem>
                  </DropdownMenuGroup>
                </DropdownMenuContent>
              </DropdownMenu>
            </ButtonGroup>
            <ComputePicker
              servers={servers.data ?? []}
              attached={attached}
              kernelStatus={kernelStatus}
              onAttach={(id) => attach.mutate(id)}
              onStartNew={() => setStartOpen(true)}
              onStop={(id) => stop.mutate(id)}
              labUrl={running && base ? `${base}/lab` : null}
            />
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label="Notebook actions"
                >
                  <Icon icon={MoreHorizontalIcon} />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-52">
                <DropdownMenuGroup>
                  <DropdownMenuItem asChild>
                    <a href={p(slug, `/workspace/${item.id}/export`)} download>
                      <Icon icon={Download04Icon} />
                      Export as .ipynb
                    </a>
                  </DropdownMenuItem>
                  <DropdownMenuItem onSelect={() => setShortcutsOpen(true)}>
                    <Icon icon={KeyboardIcon} />
                    Keyboard shortcuts
                  </DropdownMenuItem>
                </DropdownMenuGroup>
              </DropdownMenuContent>
            </DropdownMenu>
          </>
        }
      />

      {saveState === "conflict" ? (
        <div className="border-b bg-background px-4 py-2">
          <Alert className="mx-auto max-w-5xl">
            <AlertTitle>
              Someone else saved this notebook while you were editing
            </AlertTitle>
            <AlertDescription>
              Reload to get their version, or keep yours and overwrite theirs.
            </AlertDescription>
            <AlertAction className="flex gap-2">
              <Button size="sm" variant="outline" onClick={onReload}>
                Reload
              </Button>
              <Button size="sm" onClick={() => void save(true)}>
                Keep mine
              </Button>
            </AlertAction>
          </Alert>
        </div>
      ) : null}
      {kernelError ? (
        <div className="border-b bg-background px-4 py-2">
          <Alert variant="destructive" className="mx-auto max-w-5xl">
            <AlertTitle>Could not connect to the kernel</AlertTitle>
            <AlertDescription>{kernelError}</AlertDescription>
          </Alert>
        </div>
      ) : null}

      <div
        ref={scroller}
        tabIndex={-1}
        className="min-h-0 flex-1 scrollbar-thin overflow-y-auto outline-none"
        onKeyDown={(e: ReactKeyboardEvent) => {
          if (e.key === "Escape") dispatch({ type: "mode", mode: "command" })
        }}
      >
        <div className="mx-auto flex w-full max-w-5xl flex-col px-6 pt-5 pb-40">
          {state.cells.map((cell, index) => (
            <Cell
              key={cell.id}
              cell={cell}
              index={index}
              selected={state.selected === cell.id}
              editing={state.selected === cell.id && state.mode === "edit"}
              isFirst={index === 0}
              isLast={index === state.cells.length - 1}
              actions={actions}
            />
          ))}
          {state.cells.length === 0 ? (
            <InsertBar
              onInsert={(type) =>
                dispatch({
                  type: "insert",
                  at: null,
                  where: "below",
                  cellType: type,
                })
              }
            />
          ) : null}
        </div>
      </div>

      <StartServerDialog
        slug={slug}
        open={startOpen}
        onOpenChange={setStartOpen}
        onStarted={(server) => attach.mutate(server.id)}
      />
      <ShortcutsDialog open={shortcutsOpen} onOpenChange={setShortcutsOpen} />
    </div>
  )
}

function NotebookHeader({
  slug,
  item,
  saveState,
  onSave,
  actions,
}: {
  slug: string
  item: WorkspaceItemDetail
  saveState: ReturnType<typeof useAutosave>["saveState"]
  onSave: () => void
  actions: React.ReactNode
}) {
  const workspace = useQuery({
    queryKey: qk.workspace(slug),
    queryFn: () => api.get<WorkspaceItem[]>(p(slug, "/workspace")),
  })
  const [name, setName] = useState(item.name)
  const rename = useMutation({
    mutationFn: (value: string) =>
      api.patch(p(slug, `/workspace/${item.id}`), { name: value }),
    onSuccess: () =>
      void queryClient.invalidateQueries({ queryKey: qk.workspace(slug) }),
    onError: (error) => {
      toast.error(error.message)
      setName(item.name)
    },
  })
  const folders = useMemo(() => {
    const byId = new Map((workspace.data ?? []).map((i) => [i.id, i]))
    const path: WorkspaceItem[] = []
    let current = item.parent_id ? byId.get(item.parent_id) : undefined
    while (current && path.length < 20) {
      path.unshift(current)
      current = current.parent_id ? byId.get(current.parent_id) : undefined
    }
    return path
  }, [workspace.data, item.parent_id])
  const commit = () => {
    const value = name.trim()
    if (!value) setName(item.name)
    else if (value !== item.name) rename.mutate(value)
  }
  return (
    <div className="flex h-12 shrink-0 items-center gap-3 border-b bg-background px-4">
      <Icon icon={Notebook01Icon} className="size-4 shrink-0 text-primary" />
      <div className="flex min-w-0 flex-1 items-center gap-1 text-xs text-muted-foreground">
        <Link
          to={`/p/${slug}/workspace`}
          className="shrink-0 hover:text-foreground"
        >
          Workspace
        </Link>
        {folders.map((folder) => (
          <span key={folder.id} className="flex min-w-0 items-center gap-1">
            <span>/</span>
            <Link
              to={`/p/${slug}/workspace?folder=${folder.id}`}
              className="truncate hover:text-foreground"
            >
              {folder.name}
            </Link>
          </span>
        ))}
        <span>/</span>
        <Input
          aria-label="Notebook name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === "Enter") e.currentTarget.blur()
            if (e.key === "Escape") {
              setName(item.name)
              e.currentTarget.blur()
            }
          }}
          className="h-7 max-w-72 min-w-24 border-transparent bg-transparent px-1.5 text-sm font-semibold text-foreground shadow-none hover:border-input focus-visible:border-ring"
          style={{ width: `${Math.max(8, name.length + 2)}ch` }}
        />
        <Badge variant="outline" className="shrink-0 font-normal">
          Python
        </Badge>
        <span className="ml-2 shrink-0">
          <SaveIndicator state={saveState} onRetry={onSave} />
        </span>
      </div>
      <div className="flex shrink-0 items-center gap-2">{actions}</div>
    </div>
  )
}
