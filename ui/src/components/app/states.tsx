import type { ReactNode } from "react"
import { Alert02Icon } from "@hugeicons/core-free-icons"

import { Icon, type IconSvgElement } from "@/components/app/icon"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty"
import { Skeleton } from "@/components/ui/skeleton"

export function LoadingRows({ rows = 5 }: { rows?: number }) {
  return (
    <div className="flex flex-col gap-2" aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-8 w-full" />
      ))}
    </div>
  )
}

export function ErrorBlock({
  error,
  title = "Something went wrong",
}: {
  error: unknown
  title?: string
}) {
  const message = error instanceof Error ? error.message : String(error)
  return (
    <Alert variant="destructive">
      <Icon icon={Alert02Icon} />
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>{message}</AlertDescription>
    </Alert>
  )
}

export function EmptyBlock({
  icon,
  title,
  description,
  children,
}: {
  icon: IconSvgElement
  title: string
  description?: ReactNode
  children?: ReactNode
}) {
  return (
    <Empty className="border border-dashed bg-surface py-12">
      <EmptyHeader>
        <EmptyMedia variant="icon">
          <Icon icon={icon} />
        </EmptyMedia>
        <EmptyTitle>{title}</EmptyTitle>
        {description ? (
          <EmptyDescription>{description}</EmptyDescription>
        ) : null}
      </EmptyHeader>
      {children ? <EmptyContent>{children}</EmptyContent> : null}
    </Empty>
  )
}
