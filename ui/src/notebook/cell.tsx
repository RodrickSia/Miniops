import { memo, useEffect, useMemo, useState } from "react"
import {
  Add01Icon,
  ArrowDown01Icon,
  ArrowUp01Icon,
  CancelCircleIcon,
  CheckmarkCircle02Icon,
  Clock01Icon,
  CodeIcon,
  Delete02Icon,
  EraserIcon,
  MoreHorizontalIcon,
  PlayIcon,
  SquareIcon,
  TextIcon,
  ViewIcon,
  ViewOffIcon,
} from "@hugeicons/core-free-icons"

import { Icon } from "@/components/app/icon"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuShortcut,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Spinner } from "@/components/ui/spinner"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { timeAgo } from "@/lib/format"
import { cn } from "@/lib/utils"
import { CodeEditor, type EditorCommands } from "@/notebook/code-editor"
import type { CellState, CellType } from "@/notebook/model"
import { CellOutputs, renderMarkdown } from "@/notebook/output"

export interface CellActions {
  select: (id: string, mode?: "command" | "edit") => void
  run: (id: string, mode: "stay" | "advance" | "insert") => void
  change: (id: string, source: string) => void
  insert: (id: string, where: "above" | "below", type: CellType) => void
  remove: (id: string) => void
  move: (id: string, delta: -1 | 1) => void
  changeType: (id: string, type: CellType) => void
  toggleOutput: (id: string) => void
  clearOutput: (id: string) => void
  editMarkdown: (id: string, editing: boolean) => void
  interrupt: () => void
  escape: (id: string) => void
  navigate: (id: string, direction: -1 | 1) => void
  save: () => void
  complete: (
    code: string,
    pos: number
  ) => Promise<{ matches: string[]; start: number; end: number } | null>
}

function formatSeconds(ms: number) {
  if (ms < 1000) return `${ms} ms`
  if (ms < 60_000) return `${(ms / 1000).toFixed(ms < 10_000 ? 2 : 1)} s`
  const m = Math.floor(ms / 60_000)
  return `${m} min ${Math.round((ms % 60_000) / 1000)} s`
}

/** Live timer for the running cell. Only this small component re-renders every 100 ms. */
function Elapsed({ since }: { since: number | null }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 100)
    return () => window.clearInterval(timer)
  }, [])
  return (
    <span className="tabular">
      {since === null ? "" : formatSeconds(Math.max(0, now - since))}
    </span>
  )
}

function CellFooter({ cell }: { cell: CellState }) {
  if (cell.type !== "code") return null
  const failed = cell.outputs.some((o) => o.output_type === "error")
  if (cell.run === "queued") {
    return (
      <span className="flex items-center gap-1.5">
        <Icon icon={Clock01Icon} className="size-3" />
        Waiting to run
      </span>
    )
  }
  if (cell.run === "running") {
    return (
      <span className="flex items-center gap-1.5 text-running">
        <Spinner className="size-3" />
        Running <Elapsed since={cell.startedAt} />
      </span>
    )
  }
  if (cell.durationMs === null) return null
  return (
    <span
      className={cn(
        "flex items-center gap-1.5",
        failed ? "text-destructive" : undefined
      )}
    >
      <Icon
        icon={failed ? CancelCircleIcon : CheckmarkCircle02Icon}
        className={cn("size-3", failed ? undefined : "text-success")}
      />
      {failed ? "Failed after" : "Took"} {formatSeconds(cell.durationMs)}
      {cell.lastRunAt ? (
        <span className="text-muted-foreground/80">
          · {timeAgo(new Date(cell.lastRunAt).toISOString())}
        </span>
      ) : null}
    </span>
  )
}

function ToolbarButton({
  label,
  icon,
  onClick,
  disabled,
}: {
  label: string
  icon: typeof PlayIcon
  onClick: () => void
  disabled?: boolean
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          variant="ghost"
          size="icon-xs"
          aria-label={label}
          onClick={onClick}
          disabled={disabled}
          className="text-muted-foreground"
        >
          <Icon icon={icon} />
        </Button>
      </TooltipTrigger>
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  )
}

export const Cell = memo(function Cell({
  cell,
  index,
  selected,
  editing,
  isFirst,
  isLast,
  actions,
}: {
  cell: CellState
  index: number
  selected: boolean
  editing: boolean
  isFirst: boolean
  isLast: boolean
  actions: CellActions
}) {
  const commands = useMemo<EditorCommands>(
    () => ({
      onChange: (value) => actions.change(cell.id, value),
      onRun: (mode) => actions.run(cell.id, mode),
      onEscape: () => actions.escape(cell.id),
      onFocus: () => actions.select(cell.id, "edit"),
      onNavigate: (direction) => actions.navigate(cell.id, direction),
      onSave: actions.save,
      complete: cell.type === "code" ? actions.complete : undefined,
    }),
    [actions, cell.id, cell.type]
  )
  const showMarkdownEditor =
    cell.type === "markdown" && (cell.editing || cell.source.trim() === "")
  const busy = cell.run !== "idle"

  return (
    <div className="group/cell relative" data-cell-id={cell.id}>
      <div
        onMouseDown={() => {
          if (!selected) actions.select(cell.id)
        }}
        className={cn(
          "relative rounded-lg border bg-card transition-[border-color,box-shadow]",
          selected
            ? editing
              ? "border-primary/70 shadow-[0_0_0_3px] shadow-primary/10"
              : "border-primary/45"
            : "border-border hover:border-ring/35"
        )}
      >
        {/* left accent for the selected cell, as in classic notebook UIs */}
        <span
          aria-hidden="true"
          className={cn(
            "absolute inset-y-2 -left-[3px] w-[3px] rounded-full transition-colors",
            selected ? "bg-primary" : "bg-transparent"
          )}
        />
        <div className="flex h-8 items-center gap-1 pr-1.5 pl-1">
          {cell.type === "code" ? (
            <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon-xs"
                  aria-label={busy ? "Interrupt" : "Run cell"}
                  onClick={(e) => {
                    e.stopPropagation()
                    if (busy) actions.interrupt()
                    else actions.run(cell.id, "stay")
                  }}
                  className={cn(busy ? "text-running" : "text-primary")}
                >
                  {cell.run === "queued" ? (
                    <Spinner />
                  ) : (
                    <Icon icon={busy ? SquareIcon : PlayIcon} />
                  )}
                </Button>
              </TooltipTrigger>
              <TooltipContent>
                {busy ? "Interrupt kernel" : "Run cell (⇧↵ run and advance)"}
              </TooltipContent>
            </Tooltip>
          ) : (
            <span className="flex size-6 items-center justify-center text-muted-foreground">
              <Icon icon={TextIcon} className="size-3.5" />
            </span>
          )}
          <span className="font-mono text-[11px] text-muted-foreground tabular">
            {cell.type === "code"
              ? `[${cell.run === "queued" ? "*" : (cell.executionCount ?? " ")}]`
              : `Cell ${index + 1}`}
          </span>
          <span className="text-[11px] font-medium text-muted-foreground/90">
            {cell.type === "code" ? "Python" : "Markdown"}
          </span>
          <div
            className={cn(
              "ml-auto flex items-center gap-0.5 transition-opacity",
              selected
                ? "opacity-100"
                : "opacity-0 group-hover/cell:opacity-100 focus-within:opacity-100"
            )}
          >
            <ToolbarButton
              label="Move up"
              icon={ArrowUp01Icon}
              disabled={isFirst}
              onClick={() => actions.move(cell.id, -1)}
            />
            <ToolbarButton
              label="Move down"
              icon={ArrowDown01Icon}
              disabled={isLast}
              onClick={() => actions.move(cell.id, 1)}
            />
            {cell.type === "code" && cell.outputs.length > 0 ? (
              <ToolbarButton
                label={cell.outputCollapsed ? "Show output" : "Hide output"}
                icon={cell.outputCollapsed ? ViewIcon : ViewOffIcon}
                onClick={() => actions.toggleOutput(cell.id)}
              />
            ) : null}
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon-xs"
                  aria-label="Cell actions"
                  className="text-muted-foreground"
                >
                  <Icon icon={MoreHorizontalIcon} />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-52">
                <DropdownMenuGroup>
                  <DropdownMenuItem
                    onSelect={() => actions.insert(cell.id, "above", "code")}
                  >
                    <Icon icon={Add01Icon} />
                    Add cell above
                    <DropdownMenuShortcut>A</DropdownMenuShortcut>
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    onSelect={() => actions.insert(cell.id, "below", "code")}
                  >
                    <Icon icon={Add01Icon} />
                    Add cell below
                    <DropdownMenuShortcut>B</DropdownMenuShortcut>
                  </DropdownMenuItem>
                </DropdownMenuGroup>
                <DropdownMenuSeparator />
                <DropdownMenuGroup>
                  {cell.type === "code" ? (
                    <DropdownMenuItem
                      onSelect={() => actions.changeType(cell.id, "markdown")}
                    >
                      <Icon icon={TextIcon} />
                      Convert to Markdown
                      <DropdownMenuShortcut>M</DropdownMenuShortcut>
                    </DropdownMenuItem>
                  ) : (
                    <DropdownMenuItem
                      onSelect={() => actions.changeType(cell.id, "code")}
                    >
                      <Icon icon={CodeIcon} />
                      Convert to code
                      <DropdownMenuShortcut>Y</DropdownMenuShortcut>
                    </DropdownMenuItem>
                  )}
                  {cell.type === "code" ? (
                    <DropdownMenuItem
                      onSelect={() => actions.clearOutput(cell.id)}
                      disabled={cell.outputs.length === 0}
                    >
                      <Icon icon={EraserIcon} />
                      Clear output
                    </DropdownMenuItem>
                  ) : null}
                </DropdownMenuGroup>
                <DropdownMenuSeparator />
                <DropdownMenuGroup>
                  <DropdownMenuItem
                    variant="destructive"
                    onSelect={() => actions.remove(cell.id)}
                  >
                    <Icon icon={Delete02Icon} />
                    Delete cell
                    <DropdownMenuShortcut>D D</DropdownMenuShortcut>
                  </DropdownMenuItem>
                </DropdownMenuGroup>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </div>

        {cell.type === "code" || showMarkdownEditor ? (
          <div
            className={cn(
              "border-t",
              cell.type === "code" ? "bg-code" : "bg-card"
            )}
          >
            <CodeEditor
              value={cell.source}
              language={cell.type === "code" ? "python" : "markdown"}
              autoFocus={editing}
              commands={commands}
              placeholder={
                cell.type === "code"
                  ? "Write Python. Shift+Enter runs the cell."
                  : "Write Markdown. Shift+Enter renders it."
              }
            />
          </div>
        ) : (
          <div
            className="nb-prose border-t px-4 py-3"
            onDoubleClick={() => actions.editMarkdown(cell.id, true)}
            dangerouslySetInnerHTML={{ __html: renderMarkdown(cell.source) }}
          />
        )}

        {cell.type === "code" && cell.outputs.length > 0 ? (
          cell.outputCollapsed ? (
            <button
              type="button"
              onClick={() => actions.toggleOutput(cell.id)}
              className="w-full border-t px-3 py-1.5 text-left text-xs text-muted-foreground hover:bg-muted/50"
            >
              Output hidden · {cell.outputs.length} item
              {cell.outputs.length === 1 ? "" : "s"}
            </button>
          ) : (
            <div className="max-h-[36rem] scrollbar-thin overflow-auto border-t px-3 py-2.5">
              <CellOutputs outputs={cell.outputs} />
            </div>
          )
        ) : null}

        {cell.type === "code" && (busy || cell.durationMs !== null) ? (
          <div className="flex h-6 items-center border-t px-3 text-[11px] text-muted-foreground">
            <CellFooter cell={cell} />
          </div>
        ) : null}
      </div>
      <InsertBar onInsert={(type) => actions.insert(cell.id, "below", type)} />
    </div>
  )
})

/** Thin hover target between cells with "+ Code" and "+ Text". */
export function InsertBar({
  onInsert,
}: {
  onInsert: (type: CellType) => void
}) {
  return (
    <div className="group/insert relative flex h-5 items-center justify-center">
      <span className="absolute inset-x-6 top-1/2 h-px bg-transparent transition-colors group-hover/insert:bg-border" />
      <div className="relative flex gap-1 opacity-0 transition-opacity group-hover/insert:opacity-100 focus-within:opacity-100">
        <Button
          variant="outline"
          size="xs"
          className="h-5 rounded-full bg-background px-2 text-[11px]"
          onClick={() => onInsert("code")}
        >
          <Icon icon={Add01Icon} data-icon="inline-start" />
          Code
        </Button>
        <Button
          variant="outline"
          size="xs"
          className="h-5 rounded-full bg-background px-2 text-[11px]"
          onClick={() => onInsert("markdown")}
        >
          <Icon icon={Add01Icon} data-icon="inline-start" />
          Text
        </Button>
      </div>
    </div>
  )
}
