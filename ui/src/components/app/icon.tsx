import { HugeiconsIcon, type IconSvgElement } from "@hugeicons/react"

export type { IconSvgElement }

/** Project-wide icon wrapper (Hugeicons, stroke weight tuned for the compact UI). */
export function Icon({
  icon,
  className,
  strokeWidth = 1.8,
  ...props
}: { icon: IconSvgElement; className?: string; strokeWidth?: number } & Record<
  `data-${string}`,
  string
>) {
  return (
    <HugeiconsIcon
      icon={icon}
      strokeWidth={strokeWidth}
      className={className}
      {...props}
    />
  )
}
