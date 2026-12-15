import type { NotebookCell, NotebookContent, NotebookOutput } from "@/lib/types"
import { randomHex } from "@/lib/id"

export type CellType = "code" | "markdown"

export interface CellState {
  id: string
  type: CellType
  source: string
  outputs: NotebookOutput[]
  executionCount: number | null
  /** queued: sent to the kernel, waiting; running: the kernel is executing it */
  run: "idle" | "queued" | "running"
  startedAt: number | null
  durationMs: number | null
  lastRunAt: number | null
  editing: boolean
  outputCollapsed: boolean
  /** a clear_output(wait=True) arrived: clear when the next output comes */
  clearPending: boolean
}

export interface NotebookState {
  cells: CellState[]
  selected: string | null
  mode: "command" | "edit"
  metadata: Record<string, unknown>
  /** bumped on every content change that should be saved */
  version: number
}

const newId = () => randomHex(8)

const joinSource = (source: string | string[] | undefined) =>
  Array.isArray(source) ? source.join("") : (source ?? "")

export function makeCell(type: CellType, source = ""): CellState {
  return {
    id: newId(),
    type,
    source,
    outputs: [],
    executionCount: null,
    run: "idle",
    startedAt: null,
    durationMs: null,
    lastRunAt: null,
    editing: type === "markdown" && source === "",
    outputCollapsed: false,
    clearPending: false,
  }
}

export function fromContent(content: NotebookContent | null): NotebookState {
  const cells = (content?.cells ?? []).map((cell: NotebookCell) => {
    const type: CellType = cell.cell_type === "markdown" ? "markdown" : "code"
    const meta = (cell.metadata ?? {}) as Record<string, unknown>
    const mb = (meta.minibricks ?? {}) as {
      duration_ms?: number
      last_run_at?: number
    }
    return {
      ...makeCell(type, joinSource(cell.source)),
      id: typeof cell.id === "string" && cell.id ? cell.id : newId(),
      outputs: (cell.outputs ?? []).map((o) => ({
        ...o,
        text: Array.isArray(o.text) ? o.text.join("") : o.text,
      })),
      executionCount: cell.execution_count ?? null,
      durationMs: mb.duration_ms ?? null,
      lastRunAt: mb.last_run_at ?? null,
      editing: false,
    }
  })
  return {
    cells: cells.length ? cells : [makeCell("code")],
    selected: cells[0]?.id ?? null,
    mode: "command",
    metadata: content?.metadata ?? {},
    version: 0,
  }
}

export function toContent(state: NotebookState): NotebookContent {
  return {
    cells: state.cells.map((cell) => {
      const metadata: Record<string, unknown> = {}
      if (cell.durationMs !== null)
        metadata.minibricks = {
          duration_ms: cell.durationMs,
          last_run_at: cell.lastRunAt,
        }
      return cell.type === "markdown"
        ? { id: cell.id, cell_type: "markdown", source: cell.source, metadata }
        : {
            id: cell.id,
            cell_type: "code",
            source: cell.source,
            metadata,
            outputs: cell.outputs,
            execution_count: cell.executionCount,
          }
    }),
    metadata: {
      ...state.metadata,
      kernelspec: {
        name: "python3",
        display_name: "Python 3",
        language: "python",
      },
      language_info: { name: "python" },
    },
    nbformat: 4,
    nbformat_minor: 5,
  }
}

export type Action =
  | { type: "load"; state: NotebookState }
  | { type: "select"; id: string | null; mode?: "command" | "edit" }
  | { type: "mode"; mode: "command" | "edit" }
  | { type: "source"; id: string; source: string }
  | {
      type: "insert"
      at: string | null
      where: "above" | "below"
      cellType: CellType
      select?: boolean
    }
  | { type: "delete"; id: string }
  | { type: "move"; id: string; delta: -1 | 1 }
  | { type: "changeType"; id: string; cellType: CellType }
  | { type: "editMarkdown"; id: string; editing: boolean }
  | { type: "toggleOutput"; id: string }
  | { type: "clearOutputs"; id?: string }
  | { type: "queue"; id: string }
  | { type: "start"; id: string; executionCount: number | null }
  | { type: "output"; id: string; output: NotebookOutput }
  | { type: "clear"; id: string; wait: boolean }
  | {
      type: "done"
      id: string
      executionCount: number | null
      aborted: boolean
    }
  | { type: "abortAll" }

/** Apply carriage returns like a terminal so progress bars do not pile up. */
function applyCarriageReturns(text: string): string {
  if (!text.includes("\r")) return text
  return text
    .split("\n")
    .map((line) => {
      const parts = line.split("\r")
      return parts.length > 1
        ? (parts.filter((p) => p !== "").pop() ?? "")
        : line
    })
    .join("\n")
}

function appendOutput(
  outputs: NotebookOutput[],
  output: NotebookOutput
): NotebookOutput[] {
  const last = outputs[outputs.length - 1]
  if (
    output.output_type === "stream" &&
    last?.output_type === "stream" &&
    last.name === output.name
  ) {
    const text = applyCarriageReturns(`${last.text ?? ""}${output.text ?? ""}`)
    return [...outputs.slice(0, -1), { ...last, text }]
  }
  if (output.output_type === "stream")
    return [
      ...outputs,
      { ...output, text: applyCarriageReturns(String(output.text ?? "")) },
    ]
  return [...outputs, output]
}

function updateCell(
  state: NotebookState,
  id: string,
  fn: (cell: CellState) => CellState,
  save = true
): NotebookState {
  let changed = false
  const cells = state.cells.map((cell) => {
    if (cell.id !== id) return cell
    changed = true
    return fn(cell)
  })
  return changed
    ? { ...state, cells, version: save ? state.version + 1 : state.version }
    : state
}

export function reducer(state: NotebookState, action: Action): NotebookState {
  switch (action.type) {
    case "load":
      return action.state
    case "select":
      return { ...state, selected: action.id, mode: action.mode ?? state.mode }
    case "mode":
      return { ...state, mode: action.mode }
    case "source":
      return updateCell(state, action.id, (cell) => ({
        ...cell,
        source: action.source,
      }))
    case "insert": {
      const cell = makeCell(action.cellType)
      const index = action.at
        ? state.cells.findIndex((c) => c.id === action.at)
        : -1
      const position =
        index < 0
          ? state.cells.length
          : action.where === "above"
            ? index
            : index + 1
      const cells = [
        ...state.cells.slice(0, position),
        cell,
        ...state.cells.slice(position),
      ]
      return {
        ...state,
        cells,
        selected: action.select === false ? state.selected : cell.id,
        mode: action.select === false ? state.mode : "edit",
        version: state.version + 1,
      }
    }
    case "delete": {
      if (state.cells.length === 1) {
        const fresh = makeCell("code")
        return {
          ...state,
          cells: [fresh],
          selected: fresh.id,
          version: state.version + 1,
        }
      }
      const index = state.cells.findIndex((c) => c.id === action.id)
      const cells = state.cells.filter((c) => c.id !== action.id)
      const next = cells[Math.min(index, cells.length - 1)]
      return {
        ...state,
        cells,
        selected: next?.id ?? null,
        mode: "command",
        version: state.version + 1,
      }
    }
    case "move": {
      const index = state.cells.findIndex((c) => c.id === action.id)
      const target = index + action.delta
      if (index < 0 || target < 0 || target >= state.cells.length) return state
      const cells = [...state.cells]
      ;[cells[index], cells[target]] = [cells[target], cells[index]]
      return { ...state, cells, version: state.version + 1 }
    }
    case "changeType":
      return updateCell(state, action.id, (cell) =>
        cell.type === action.cellType
          ? cell
          : {
              ...cell,
              type: action.cellType,
              outputs: [],
              executionCount: null,
              editing: action.cellType === "markdown",
            }
      )
    case "editMarkdown":
      return updateCell(
        state,
        action.id,
        (cell) => ({ ...cell, editing: action.editing }),
        false
      )
    case "toggleOutput":
      return updateCell(
        state,
        action.id,
        (cell) => ({ ...cell, outputCollapsed: !cell.outputCollapsed }),
        false
      )
    case "clearOutputs":
      return {
        ...state,
        cells: state.cells.map((cell) =>
          action.id && cell.id !== action.id
            ? cell
            : { ...cell, outputs: [], executionCount: null, durationMs: null }
        ),
        version: state.version + 1,
      }
    case "queue":
      return updateCell(
        state,
        action.id,
        (cell) => ({
          ...cell,
          run: "queued",
          outputs: [],
          clearPending: false,
          startedAt: null,
        }),
        false
      )
    case "start":
      return updateCell(
        state,
        action.id,
        (cell) => ({
          ...cell,
          run: "running",
          startedAt: Date.now(),
          executionCount: action.executionCount ?? cell.executionCount,
        }),
        false
      )
    case "output":
      return updateCell(
        state,
        action.id,
        (cell) => ({
          ...cell,
          outputs: appendOutput(
            cell.clearPending ? [] : cell.outputs,
            action.output
          ),
          clearPending: false,
        }),
        false
      )
    case "clear":
      return updateCell(
        state,
        action.id,
        (cell) =>
          action.wait
            ? { ...cell, clearPending: true }
            : { ...cell, outputs: [], clearPending: false },
        false
      )
    case "done":
      return updateCell(state, action.id, (cell) => {
        const now = Date.now()
        if (action.aborted && cell.run === "queued")
          return { ...cell, run: "idle" }
        return {
          ...cell,
          run: "idle",
          executionCount: action.executionCount ?? cell.executionCount,
          durationMs: cell.startedAt ? now - cell.startedAt : cell.durationMs,
          lastRunAt: now,
          clearPending: false,
        }
      })
    case "abortAll":
      return {
        ...state,
        cells: state.cells.map((cell) =>
          cell.run === "idle" ? cell : { ...cell, run: "idle" }
        ),
      }
  }
}
