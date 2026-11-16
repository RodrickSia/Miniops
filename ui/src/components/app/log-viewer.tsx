import { useQuery } from "@tanstack/react-query"
import {
  memo,
  useDeferredValue,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react"
import {
  ArrowDownDoubleIcon,
  Download04Icon,
  Search01Icon,
  TextWrapIcon,
} from "@hugeicons/core-free-icons"

import { Icon } from "@/components/app/icon"
import { Button } from "@/components/ui/button"
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
} from "@/components/ui/input-group"
import { Spinner } from "@/components/ui/spinner"
import { Toggle } from "@/components/ui/toggle"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { ansiToHtml } from "@/lib/ansi"
import { api, p } from "@/lib/api"
import { queryClient } from "@/lib/query"
import { qk } from "@/lib/query"
import type { LogLine, Run } from "@/lib/types"
import { cn } from "@/lib/utils"

type Line = { id: number; line: string; stream: string }

const CHUNK = 250
const ACTIVE = new Set(["queued", "scheduled", "running"])

async function fetchAll(slug: string, runId: string): Promise<Line[]> {
  const out: Line[] = []
  let after = 0
  for (let i = 0; i < 50; i += 1) {
    const page = await api.get<{
      lines: LogLine[]
      next: number
      complete: boolean
    }>(p(slug, `/runs/${runId}/logs?after=${after}&limit=10000`))
    out.push(...page.lines)
    if (page.lines.length < 10000) break
    after = page.next
  }
  return out
}

/** Append lines while keeping full chunks as the same arrays, so memoised chunks do not re-render. */
function appendChunks(chunks: Line[][], lines: Line[]): Line[][] {
  if (lines.length === 0) return chunks
  const next = chunks.slice()
  let last = next.length ? next[next.length - 1].slice() : []
  if (next.length) next[next.length - 1] = last
  else next.push(last)
  for (const line of lines) {
    if (last.length >= CHUNK) {
      last = []
      next.push(last)
    }
    last.push(line)
  }
  return next
}

function toChunks(lines: Line[]): Line[][] {
  return appendChunks([], lines)
}

const LogChunk = memo(function LogChunk({
  lines,
  start,
}: {
  lines: Line[]
  start: number
}) {
  return (
    <div
      style={{
        contentVisibility: "auto",
        containIntrinsicSize: `auto ${lines.length * 19}px`,
      }}
    >
      {lines.map((line, i) => (
        <div
          key={start + i}
          className={cn(
            "flex hover:bg-muted/60",
            line.stream === "stderr" && "text-warning"
          )}
        >
          <span className="w-12 shrink-0 pr-3 text-right text-muted-foreground/60 tabular select-none">
            {start + i + 1}
          </span>
          <span
            className="min-w-0 flex-1"
            dangerouslySetInnerHTML={{ __html: ansiToHtml(line.line) || " " }}
          />
        </div>
      ))}
    </div>
  )
})

/** Live (server-sent events) while the run is active; the full stored log once it has finished. */
export function LogViewer({
  slug,
  run,
  className,
}: {
  slug: string
  run: Run
  className?: string
}) {
  const live = ACTIVE.has(run.status)
  const [chunks, setChunks] = useState<Line[][]>([])
  const [streamError, setStreamError] = useState(false)
  const [wrap, setWrap] = useState(true)
  const [filter, setFilter] = useState("")
  const deferredFilter = useDeferredValue(filter)
  const box = useRef<HTMLDivElement>(null)
  const follow = useRef(true)

  const stored = useQuery({
    queryKey: ["logs", slug, run.id, run.status],
    queryFn: () => fetchAll(slug, run.id),
    enabled: !live,
    staleTime: Infinity,
  })

  useEffect(() => {
    if (!live) return
    const source = new EventSource(p(slug, `/runs/${run.id}/logs/stream`), {
      withCredentials: true,
    })
    let buffer: Line[] = []
    // every (re)connection replays the log from the start
    source.onopen = () => {
      buffer = []
      setChunks([])
      setStreamError(false)
    }
    source.onmessage = (event) => {
      try {
        buffer.push(JSON.parse(event.data as string) as Line)
      } catch {
        /* keep-alive comments are not messages */
      }
    }
    source.addEventListener("end", () => {
      source.close()
      void queryClient.invalidateQueries({ queryKey: qk.run(slug, run.id) })
    })
    source.onerror = () => setStreamError(true)
    const flush = window.setInterval(() => {
      if (buffer.length === 0) return
      const batch = buffer
      buffer = []
      setChunks((prev) => appendChunks(prev, batch))
    }, 200)
    return () => {
      window.clearInterval(flush)
      source.close()
    }
  }, [live, slug, run.id])

  const shown = useMemo(
    () => (live ? chunks : stored.data ? toChunksMemo(stored.data) : []),
    [live, chunks, stored.data]
  )
  const total = useMemo(() => shown.reduce((n, c) => n + c.length, 0), [shown])

  const matches = useMemo(() => {
    const q = deferredFilter.trim().toLowerCase()
    if (!q) return null
    const out: { n: number; line: Line }[] = []
    let n = 0
    for (const chunk of shown) {
      for (const line of chunk) {
        n += 1
        if (line.line.toLowerCase().includes(q)) out.push({ n, line })
        if (out.length >= 5000) return out
      }
    }
    return out
  }, [deferredFilter, shown])

  // keep the newest line in view while following
  useLayoutEffect(() => {
    const el = box.current
    if (el && follow.current && !matches) el.scrollTop = el.scrollHeight
  }, [total, matches])

  const download = () => {
    const text = shown
      .flat()
      .map((l) => l.line)
      .join("\n")
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }))
    const a = document.createElement("a")
    a.href = url
    a.download = `${run.name}-${run.id.slice(0, 8)}.log`
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <div
      className={cn(
        "flex min-h-0 flex-col overflow-hidden rounded-lg border bg-card",
        className
      )}
    >
      <div className="flex h-10 shrink-0 items-center gap-2 border-b px-2">
        <InputGroup className="h-7 w-64">
          <InputGroupAddon>
            <Icon icon={Search01Icon} />
          </InputGroupAddon>
          <InputGroupInput
            placeholder="Find in logs"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            aria-label="Find in logs"
          />
        </InputGroup>
        <span className="text-xs text-muted-foreground tabular">
          {matches
            ? `${matches.length} matching of ${total} lines`
            : `${total.toLocaleString("en")} lines`}
        </span>
        {live ? (
          <span className="flex items-center gap-1.5 text-xs text-running">
            <Spinner className="size-3" />
            {streamError ? "Reconnecting" : "Streaming"}
          </span>
        ) : null}
        <div className="ml-auto flex items-center gap-1">
          <Tooltip>
            <TooltipTrigger asChild>
              <Toggle
                size="sm"
                pressed={wrap}
                onPressedChange={setWrap}
                aria-label="Wrap lines"
              >
                <Icon icon={TextWrapIcon} />
              </Toggle>
            </TooltipTrigger>
            <TooltipContent>Wrap long lines</TooltipContent>
          </Tooltip>
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label="Jump to the end"
                onClick={() => {
                  follow.current = true
                  if (box.current)
                    box.current.scrollTop = box.current.scrollHeight
                }}
              >
                <Icon icon={ArrowDownDoubleIcon} />
              </Button>
            </TooltipTrigger>
            <TooltipContent>Jump to the end</TooltipContent>
          </Tooltip>
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label="Download log"
                onClick={download}
                disabled={total === 0}
              >
                <Icon icon={Download04Icon} />
              </Button>
            </TooltipTrigger>
            <TooltipContent>Download</TooltipContent>
          </Tooltip>
        </div>
      </div>
      <div
        ref={box}
        onScroll={(e) => {
          const el = e.currentTarget
          follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40
        }}
        className={cn(
          "min-h-0 flex-1 scrollbar-thin overflow-auto bg-code py-2 font-mono text-[12px] leading-[19px]",
          wrap ? "break-all whitespace-pre-wrap" : "whitespace-pre"
        )}
      >
        {!live && stored.isPending ? (
          <p className="px-4 text-muted-foreground">Loading logs…</p>
        ) : total === 0 ? (
          <p className="px-4 text-muted-foreground">
            {live
              ? run.status === "running"
                ? "Waiting for output…"
                : `The run is ${run.status}. Logs appear when it starts.`
              : "This run produced no output."}
          </p>
        ) : matches ? (
          matches.map(({ n, line }) => (
            <div key={n} className="flex hover:bg-muted/60">
              <span className="w-12 shrink-0 pr-3 text-right text-muted-foreground/60 tabular select-none">
                {n}
              </span>
              <span
                className="min-w-0 flex-1"
                dangerouslySetInnerHTML={{ __html: ansiToHtml(line.line) }}
              />
            </div>
          ))
        ) : (
          shown.map((chunk, i) => (
            <LogChunk key={i} lines={chunk} start={i * CHUNK} />
          ))
        )}
      </div>
    </div>
  )
}

const chunkCache = new WeakMap<Line[], Line[][]>()
function toChunksMemo(lines: Line[]): Line[][] {
  let chunks = chunkCache.get(lines)
  if (!chunks) {
    chunks = toChunks(lines)
    chunkCache.set(lines, chunks)
  }
  return chunks
}
