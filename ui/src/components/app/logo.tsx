import { cn } from "@/lib/utils"

/** MiniBricks mark: three offset bricks climbing to the right. */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      aria-hidden="true"
      className={cn("size-6", className)}
    >
      <rect
        x="2"
        y="14"
        width="9"
        height="6"
        rx="1.5"
        className="fill-primary/45"
      />
      <rect
        x="7.5"
        y="8.5"
        width="9"
        height="6"
        rx="1.5"
        className="fill-primary/70"
      />
      <rect
        x="13"
        y="3"
        width="9"
        height="6"
        rx="1.5"
        className="fill-primary"
      />
    </svg>
  )
}

export function Logo({ className }: { className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2", className)}>
      <LogoMark />
      <span className="text-[15px] font-semibold tracking-tight">
        Mini<span className="text-primary">Bricks</span>
      </span>
    </span>
  )
}
