import { useState } from "react"
import { Copy01Icon, Tick02Icon } from "@hugeicons/core-free-icons"

import { Icon } from "@/components/app/icon"
import { Button } from "@/components/ui/button"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { cn } from "@/lib/utils"

/**
 * navigator.clipboard only exists in secure contexts (HTTPS or localhost). On a plain-HTTP deployment,
 * fall back to copying from a hidden textarea.
 */
async function copyText(value: string): Promise<boolean> {
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(value)
      return true
    } catch {
      // fall through to the textarea copy
    }
  }
  const area = document.createElement("textarea")
  area.value = value
  area.setAttribute("readonly", "")
  area.style.position = "fixed"
  area.style.opacity = "0"
  document.body.appendChild(area)
  area.select()
  try {
    return document.execCommand("copy")
  } finally {
    area.remove()
  }
}

export function CopyButton({
  value,
  label = "Copy",
  className,
}: {
  value: string
  label?: string
  className?: string
}) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    if (!(await copyText(value))) return
    setCopied(true)
    window.setTimeout(() => setCopied(false), 1500)
  }
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          variant="ghost"
          size="icon-sm"
          className={className}
          onClick={copy}
          aria-label={label}
        >
          <Icon icon={copied ? Tick02Icon : Copy01Icon} />
        </Button>
      </TooltipTrigger>
      <TooltipContent>{copied ? "Copied" : label}</TooltipContent>
    </Tooltip>
  )
}

/** Monospace block with a copy button (install commands, curl examples, .dvc files). */
export function CodeBlock({
  code,
  className,
  wrap = false,
}: {
  code: string
  className?: string
  wrap?: boolean
}) {
  return (
    <div className={cn("group relative rounded-md border bg-code", className)}>
      <pre
        className={cn(
          "scrollbar-thin overflow-x-auto p-3 pr-10 font-mono text-[12px] leading-5 text-foreground",
          wrap && "break-all whitespace-pre-wrap"
        )}
      >
        {code}
      </pre>
      <CopyButton
        value={code}
        className="absolute top-1.5 right-1.5 opacity-70 group-hover:opacity-100"
      />
    </div>
  )
}

/** Inline monospace value with copy-on-click affordance (IDs, hashes). */
export function Mono({
  children,
  className,
}: {
  children: string
  className?: string
}) {
  return (
    <code
      className={cn(
        "rounded bg-muted px-1 py-0.5 font-mono text-[11.5px]",
        className
      )}
    >
      {children}
    </code>
  )
}
