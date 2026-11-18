import {
  Add01Icon,
  ArrowDown01Icon,
  CheckmarkCircle02Icon,
  LinkSquare02Icon,
  Plug01Icon,
  StopCircleIcon,
  Unlink01Icon,
} from "@hugeicons/core-free-icons"

import { Icon } from "@/components/app/icon"
import { Dot, StatusDot } from "@/components/app/status"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Kbd, KbdGroup } from "@/components/ui/kbd"
import { Spinner } from "@/components/ui/spinner"
import type { NotebookServer } from "@/lib/types"
import { cn } from "@/lib/utils"
import type { KernelStatus } from "@/notebook/kernel"
import type { SaveState } from "@/notebook/use-autosave"

const ACTIVE = new Set(["queued", "scheduled", "running"])

export function serverLabel(server: NotebookServer) {
  const where = server.compute_type === "serverless" ? "Serverless" : "Machine"
  return `${where} · ${server.size}`
}

const KERNEL_TEXT: Record<KernelStatus, string> = {
  disconnected: "Not connected",
  connecting: "Connecting",
  starting: "Starting kernel",
  idle: "Idle",
  busy: "Busy",
  restarting: "Restarting",
  dead: "Kernel died",
}

/** Button that shows what the notebook is attached to, and lets you attach, start, detach or stop. */
export function ComputePicker({
  servers,
  attached,
  kernelStatus,
  onAttach,
  onStartNew,
  onStop,
  labUrl,
}: {
  servers: NotebookServer[]
  attached: NotebookServer | null
  kernelStatus: KernelStatus
  onAttach: (serverId: string | null) => void
  onStartNew: () => void
  onStop: (serverId: string) => void
  labUrl: string | null
}) {
  const active = servers.filter((s) => ACTIVE.has(s.status))
  const attachedActive = attached && ACTIVE.has(attached.status)
  let label = "Connect"
  let tone: string | null = null
  if (attached) {
    label = attached.name
    if (attached.status === "running")
      tone =
        kernelStatus === "busy"
          ? "running"
          : kernelStatus === "idle"
            ? "succeeded"
            : "queued"
    else tone = attached.status
  }
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" className="max-w-64 gap-2">
          {tone ? (
            <Dot status={tone} />
          ) : (
            <Icon icon={Plug01Icon} data-icon="inline-start" />
          )}
          <span className="truncate">{label}</span>
          {attached && attached.status === "running" ? (
            <span className="text-muted-foreground">
              {KERNEL_TEXT[kernelStatus]}
            </span>
          ) : attachedActive ? (
            <span className="text-muted-foreground capitalize">
              {attached.status}…
            </span>
          ) : null}
          <Icon icon={ArrowDown01Icon} data-icon="inline-end" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-80">
        <DropdownMenuLabel>Notebook servers in this project</DropdownMenuLabel>
        <DropdownMenuGroup>
          {active.length === 0 ? (
            <p className="px-2 py-2 text-xs text-muted-foreground">
              No servers are running. Start one to run cells.
            </p>
          ) : (
            active.map((server) => (
              <DropdownMenuItem
                key={server.id}
                onSelect={() => onAttach(server.id)}
                className="items-start"
              >
                <span className="mt-1">
                  <StatusDot status={server.status} />
                </span>
                <span className="flex min-w-0 flex-1 flex-col">
                  <span className="truncate font-medium">{server.name}</span>
                  <span className="text-[11px] text-muted-foreground">
                    {serverLabel(server)} · {server.environment ?? "custom"} ·{" "}
                    {server.owner ?? "unknown"}
                  </span>
                </span>
                {attached?.id === server.id ? (
                  <Icon
                    icon={CheckmarkCircle02Icon}
                    className="mt-0.5 text-primary"
                  />
                ) : null}
              </DropdownMenuItem>
            ))
          )}
        </DropdownMenuGroup>
        <DropdownMenuSeparator />
        <DropdownMenuGroup>
          <DropdownMenuItem onSelect={onStartNew}>
            <Icon icon={Add01Icon} />
            Start a new server…
          </DropdownMenuItem>
          {labUrl ? (
            <DropdownMenuItem asChild>
              <a href={labUrl} target="_blank" rel="noreferrer">
                <Icon icon={LinkSquare02Icon} />
                Open in JupyterLab
              </a>
            </DropdownMenuItem>
          ) : null}
        </DropdownMenuGroup>
        {attached ? (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuGroup>
              <DropdownMenuItem onSelect={() => onAttach(null)}>
                <Icon icon={Unlink01Icon} />
                Detach
              </DropdownMenuItem>
              {attachedActive ? (
                <DropdownMenuItem
                  variant="destructive"
                  onSelect={() => onStop(attached.id)}
                >
                  <Icon icon={StopCircleIcon} />
                  Stop server
                </DropdownMenuItem>
              ) : null}
            </DropdownMenuGroup>
          </>
        ) : null}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

export function SaveIndicator({
  state,
  onRetry,
}: {
  state: SaveState
  onRetry: () => void
}) {
  if (state === "saving") {
    return (
      <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
        <Spinner className="size-3" />
        Saving
      </span>
    )
  }
  if (state === "error") {
    return (
      <button
        type="button"
        onClick={onRetry}
        className="text-xs text-destructive hover:underline"
      >
        Save failed. Retry
      </button>
    )
  }
  return (
    <span
      className={cn(
        "text-xs",
        state === "conflict" ? "text-warning" : "text-muted-foreground"
      )}
    >
      {state === "saved" ? "Saved" : state === "dirty" ? "Edited" : "Not saved"}
    </span>
  )
}

const SHORTCUTS: { group: string; items: [string[], string][] }[] = [
  {
    group: "Run",
    items: [
      [["⇧", "↵"], "Run cell, select next"],
      [["⌘", "↵"], "Run cell"],
      [["⌥", "↵"], "Run cell, insert below"],
      [["I", "I"], "Interrupt the kernel"],
    ],
  },
  {
    group: "Command mode (press Esc)",
    items: [
      [["↵"], "Edit the selected cell"],
      [["↑"], "Select previous cell (or K)"],
      [["↓"], "Select next cell (or J)"],
      [["A"], "Insert cell above"],
      [["B"], "Insert cell below"],
      [["D", "D"], "Delete cell"],
      [["M"], "Change to Markdown"],
      [["Y"], "Change to code"],
    ],
  },
  {
    group: "Editing",
    items: [
      [["Esc"], "Leave the editor"],
      [["Tab"], "Autocomplete from the kernel"],
      [["⌘", "/"], "Toggle comment"],
      [["⌘", "S"], "Save now"],
    ],
  },
]

export function ShortcutsDialog({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Keyboard shortcuts</DialogTitle>
          <DialogDescription>
            On Windows and Linux, use Ctrl in place of ⌘ and Alt in place of ⌥.
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-4">
          {SHORTCUTS.map((section) => (
            <div key={section.group} className="flex flex-col gap-1.5">
              <h3 className="text-xs font-medium text-muted-foreground">
                {section.group}
              </h3>
              {section.items.map(([keys, text]) => (
                <div
                  key={text}
                  className="flex items-center justify-between text-[13px]"
                >
                  <span>{text}</span>
                  <KbdGroup>
                    {keys.map((key, i) => (
                      <Kbd key={`${key}-${i}`}>{key}</Kbd>
                    ))}
                  </KbdGroup>
                </div>
              ))}
            </div>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  )
}
