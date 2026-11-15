import { cn } from "@/lib/utils"

type Tone = "neutral" | "running" | "success" | "danger" | "warning" | "info"

const TONES: Record<string, Tone> = {
  queued: "neutral",
  scheduled: "info",
  pending: "neutral",
  provisioning: "info",
  building: "info",
  deploying: "info",
  running: "running",
  busy: "running",
  online: "success",
  ready: "success",
  succeeded: "success",
  failed: "danger",
  error: "danger",
  offline: "warning",
  terminating: "neutral",
  terminated: "neutral",
  cancelled: "neutral",
  stopped: "neutral",
}

const DOT: Record<Tone, string> = {
  neutral: "bg-muted-foreground/50",
  running: "bg-running",
  success: "bg-success",
  danger: "bg-destructive",
  warning: "bg-warning",
  info: "bg-primary",
}

const TEXT: Record<Tone, string> = {
  neutral: "text-muted-foreground",
  running: "text-running",
  success: "text-success",
  danger: "text-destructive",
  warning: "text-warning",
  info: "text-primary",
}

const LIVE = new Set([
  "running",
  "busy",
  "scheduled",
  "provisioning",
  "building",
  "deploying",
])

export function statusTone(status: string): Tone {
  return TONES[status] ?? "neutral"
}

/** Just the coloured dot for a status; pulses while something is in progress. */
export function Dot({
  status,
  className,
}: {
  status: string
  className?: string
}) {
  const tone = statusTone(status)
  return (
    <span
      className={cn("relative flex size-2 shrink-0", className)}
      aria-hidden
    >
      {LIVE.has(status) ? (
        <span
          className={cn(
            "absolute inline-flex size-full animate-ping rounded-full opacity-60",
            DOT[tone]
          )}
        />
      ) : null}
      <span
        className={cn("relative inline-flex size-2 rounded-full", DOT[tone])}
      />
    </span>
  )
}

/** A coloured dot plus the status (capitalised) or a label of your own (kept as written). */
export function StatusDot({
  status,
  label,
  className,
}: {
  status: string
  label?: string
  className?: string
}) {
  const tone = statusTone(status)
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 text-xs font-medium",
        label === undefined && "capitalize",
        TEXT[tone],
        className
      )}
    >
      <Dot status={status} />
      {label ?? status}
    </span>
  )
}
