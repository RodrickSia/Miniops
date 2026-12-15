import { randomHex } from "@/lib/id"

/**
 * Minimal Jupyter kernel client (messaging protocol 5.3, JSON websocket framing).
 *
 * Everything goes through the platform's authenticated proxy:
 *   /api/projects/<slug>/notebook-servers/<id>/proxy/api/...
 * The browser never sees the Jupyter token. The proxy adds it on the server side.
 */

export type KernelStatus =
  | "disconnected"
  | "connecting"
  | "starting"
  | "idle"
  | "busy"
  | "restarting"
  | "dead"

export interface JupyterMessage {
  header: {
    msg_id: string
    msg_type: string
    session: string
    username: string
    date: string
    version: string
  }
  parent_header: { msg_id?: string; msg_type?: string }
  metadata: Record<string, unknown>
  content: Record<string, unknown>
  buffers?: unknown[]
  channel: "shell" | "iopub" | "stdin" | "control"
}

export interface ExecuteHandlers {
  onStart?: (executionCount: number | null) => void
  onOutput: (output: Record<string, unknown>) => void
  onClear: (wait: boolean) => void
  onDone: (result: {
    status: "ok" | "error" | "aborted"
    executionCount: number | null
  }) => void
}

interface Pending {
  handlers: ExecuteHandlers
  reply: {
    status: "ok" | "error" | "aborted"
    executionCount: number | null
  } | null
  idle: boolean
}

const uuid = () => randomHex(32)

export class KernelConnection {
  status: KernelStatus = "disconnected"
  kernelId: string | null = null
  private ws: WebSocket | null = null
  private readonly clientSession = uuid()
  private pending = new Map<string, Pending>()
  private completions = new Map<
    string,
    (content: Record<string, unknown>) => void
  >()
  private listeners = new Set<(status: KernelStatus) => void>()
  private disposed = false
  private generation = 0
  private retries = 0
  private outbox: string[] = []

  private readonly base: string
  private readonly path: string

  constructor(base: string, path: string) {
    this.base = base
    this.path = path
  }

  onStatus(listener: (status: KernelStatus) => void): () => void {
    this.listeners.add(listener)
    listener(this.status)
    return () => this.listeners.delete(listener)
  }

  private setStatus(status: KernelStatus) {
    if (this.status === status) return
    this.status = status
    for (const listener of this.listeners) listener(status)
  }

  private async rest<T>(
    method: string,
    path: string,
    body?: unknown
  ): Promise<T> {
    const resp = await this.fetchWhileStarting(method, path, body)
    if (!resp.ok) {
      let detail = `${resp.status}`
      try {
        const data = await resp.json()
        detail = data.detail ?? data.message ?? detail
      } catch {
        /* not JSON */
      }
      throw new Error(
        typeof detail === "string" ? detail : JSON.stringify(detail)
      )
    }
    return (resp.status === 204 ? undefined : await resp.json()) as T
  }

  /**
   * A server that was just started needs a few seconds (or a pip install) before Jupyter listens; until
   * then the proxy answers 502-504. Keep asking for up to three minutes instead of failing.
   */
  private async fetchWhileStarting(
    method: string,
    path: string,
    body?: unknown
  ): Promise<Response> {
    const generation = this.generation
    const deadline = Date.now() + 180_000
    for (let attempt = 0; ; attempt += 1) {
      try {
        const resp = await this.fetchOnce(method, path, body)
        if (![502, 503, 504].includes(resp.status) || Date.now() > deadline)
          return resp
      } catch (err) {
        if (Date.now() > deadline) throw err
      }
      if (generation !== this.generation || this.disposed)
        throw new Error("disconnected")
      this.setStatus("starting")
      await new Promise((resolve) =>
        window.setTimeout(resolve, Math.min(1000 * 1.5 ** attempt, 5000))
      )
    }
  }

  private fetchOnce(
    method: string,
    path: string,
    body?: unknown
  ): Promise<Response> {
    return fetch(`${this.base}${path}`, {
      method,
      credentials: "same-origin",
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    })
  }

  /** Find this notebook's kernel session on the server, or start one. Safe to call again after dispose(). */
  async connect(): Promise<void> {
    this.disposed = false
    const generation = ++this.generation
    const stale = () => generation !== this.generation || this.disposed
    this.setStatus("connecting")
    const sessions = await this.rest<
      { id: string; path: string; kernel: { id: string } }[]
    >("GET", "/api/sessions")
    if (stale()) return
    let session = sessions.find((s) => s.path === this.path)
    if (!session) {
      this.setStatus("starting")
      session = await this.rest("POST", "/api/sessions", {
        path: this.path,
        name: this.path.split("/").pop(),
        type: "notebook",
        kernel: { name: "python3" },
      })
      if (stale()) return
    }
    this.kernelId = session!.kernel.id
    this.openSocket()
  }

  private openSocket() {
    if (this.disposed || !this.kernelId) return
    const scheme = window.location.protocol === "https:" ? "wss" : "ws"
    const url = `${scheme}://${window.location.host}${this.base}/api/kernels/${this.kernelId}/channels?session_id=${this.clientSession}`
    const ws = new WebSocket(url)
    this.ws = ws
    ws.onopen = () => {
      this.retries = 0
      for (const frame of this.outbox.splice(0)) ws.send(frame)
      this.send("shell", "kernel_info_request", {})
    }
    ws.onmessage = (event) =>
      this.handle(JSON.parse(event.data as string) as JupyterMessage)
    ws.onclose = () => {
      if (this.disposed || this.ws !== ws) return
      this.setStatus("connecting")
      this.retries += 1
      if (this.retries > 8) {
        this.setStatus("disconnected")
        return
      }
      window.setTimeout(
        () => this.openSocket(),
        Math.min(1000 * 2 ** this.retries, 15_000)
      )
    }
  }

  private send(
    channel: JupyterMessage["channel"],
    msgType: string,
    content: Record<string, unknown>
  ): string {
    const msgId = uuid()
    const message: JupyterMessage = {
      header: {
        msg_id: msgId,
        msg_type: msgType,
        session: this.clientSession,
        username: "minibricks",
        date: new Date().toISOString(),
        version: "5.3",
      },
      parent_header: {},
      metadata: {},
      content,
      buffers: [],
      channel,
    }
    const frame = JSON.stringify(message)
    if (this.ws && this.ws.readyState === WebSocket.OPEN) this.ws.send(frame)
    else this.outbox.push(frame)
    return msgId
  }

  private handle(msg: JupyterMessage) {
    const parent = msg.parent_header?.msg_id
    const type = msg.header.msg_type
    if (msg.channel === "iopub" && type === "status") {
      const state = msg.content.execution_state as string
      if (
        state === "busy" ||
        state === "idle" ||
        state === "starting" ||
        state === "restarting" ||
        state === "dead"
      ) {
        this.setStatus(
          state === "starting" ? "starting" : (state as KernelStatus)
        )
      }
      if (state === "idle" && parent) {
        const pending = this.pending.get(parent)
        if (pending) {
          pending.idle = true
          this.maybeFinish(parent)
        }
      }
      return
    }
    if (type === "kernel_info_reply" && this.status === "connecting") {
      this.setStatus("idle")
      return
    }
    if (type === "complete_reply" && parent) {
      this.completions.get(parent)?.(msg.content)
      this.completions.delete(parent)
      return
    }
    if (!parent) return
    const pending = this.pending.get(parent)
    if (!pending) return
    switch (type) {
      case "execute_input":
        pending.handlers.onStart?.(
          (msg.content.execution_count as number) ?? null
        )
        break
      case "stream":
        pending.handlers.onOutput({
          output_type: "stream",
          name: msg.content.name,
          text: msg.content.text,
        })
        break
      case "execute_result":
      case "display_data":
      case "update_display_data":
        pending.handlers.onOutput({
          output_type: type === "update_display_data" ? "display_data" : type,
          data: msg.content.data,
          metadata: msg.content.metadata ?? {},
          ...(type === "execute_result"
            ? { execution_count: msg.content.execution_count }
            : {}),
        })
        break
      case "error":
        pending.handlers.onOutput({
          output_type: "error",
          ename: msg.content.ename,
          evalue: msg.content.evalue,
          traceback: msg.content.traceback,
        })
        break
      case "clear_output":
        pending.handlers.onClear(Boolean(msg.content.wait))
        break
      case "execute_reply":
        pending.reply = {
          status: (msg.content.status as "ok" | "error" | "aborted") ?? "ok",
          executionCount: (msg.content.execution_count as number) ?? null,
        }
        if (pending.reply.status === "aborted") pending.idle = true
        this.maybeFinish(parent)
        break
    }
  }

  private maybeFinish(msgId: string) {
    const pending = this.pending.get(msgId)
    if (!pending || !pending.reply || !pending.idle) return
    this.pending.delete(msgId)
    pending.handlers.onDone(pending.reply)
  }

  execute(code: string, handlers: ExecuteHandlers): string {
    const msgId = this.send("shell", "execute_request", {
      code,
      silent: false,
      store_history: true,
      user_expressions: {},
      allow_stdin: false,
      stop_on_error: true,
    })
    this.pending.set(msgId, { handlers, reply: null, idle: false })
    return msgId
  }

  complete(
    code: string,
    cursorPos: number,
    timeoutMs = 2500
  ): Promise<{ matches: string[]; start: number; end: number } | null> {
    if (
      !this.ws ||
      this.ws.readyState !== WebSocket.OPEN ||
      this.status === "busy"
    )
      return Promise.resolve(null)
    return new Promise((resolve) => {
      const msgId = this.send("shell", "complete_request", {
        code,
        cursor_pos: cursorPos,
      })
      const timer = window.setTimeout(() => {
        this.completions.delete(msgId)
        resolve(null)
      }, timeoutMs)
      this.completions.set(msgId, (content) => {
        window.clearTimeout(timer)
        resolve({
          matches: (content.matches as string[]) ?? [],
          start: (content.cursor_start as number) ?? cursorPos,
          end: (content.cursor_end as number) ?? cursorPos,
        })
      })
    })
  }

  async interrupt() {
    if (this.kernelId)
      await this.rest("POST", `/api/kernels/${this.kernelId}/interrupt`)
  }

  async restart() {
    if (!this.kernelId) return
    this.setStatus("restarting")
    for (const [id, pending] of this.pending) {
      pending.handlers.onDone({ status: "aborted", executionCount: null })
      this.pending.delete(id)
    }
    await this.rest("POST", `/api/kernels/${this.kernelId}/restart`)
  }

  /** Abandon queued executions locally (used when the server goes away). */
  abortAll() {
    for (const [id, pending] of this.pending) {
      pending.handlers.onDone({ status: "aborted", executionCount: null })
      this.pending.delete(id)
    }
  }

  dispose() {
    this.disposed = true
    this.generation += 1
    this.abortAll()
    this.outbox = []
    this.listeners.clear()
    const ws = this.ws
    this.ws = null
    ws?.close()
    this.status = "disconnected"
  }
}
