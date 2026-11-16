import type { ReactNode } from "react"

import { Logo } from "@/components/app/logo"

/** Split layout: a quiet brand panel on the left, the form on the right. */
export function AuthLayout({
  title,
  subtitle,
  children,
}: {
  title: string
  subtitle: string
  children: ReactNode
}) {
  return (
    <div className="grid min-h-svh lg:grid-cols-[1.1fr_1fr]">
      <aside className="relative hidden overflow-hidden border-r bg-sidebar lg:flex lg:flex-col lg:justify-between lg:p-10">
        <Logo />
        <BrickField />
        <div className="relative flex max-w-md flex-col gap-3">
          <p className="text-2xl leading-snug font-semibold tracking-tight text-balance">
            Notebooks, jobs, models and endpoints in one workspace, on compute
            you choose.
          </p>
          <p className="text-sm text-muted-foreground">
            Serverless on Kubernetes, or bring your own machine. Every run is
            tracked from data version to deployed endpoint.
          </p>
        </div>
      </aside>
      <main className="flex items-center justify-center p-6">
        <div className="flex w-full max-w-sm flex-col gap-6">
          <div className="lg:hidden">
            <Logo />
          </div>
          <div className="flex flex-col gap-1">
            <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
            <p className="text-sm text-muted-foreground">{subtitle}</p>
          </div>
          {children}
        </div>
      </main>
    </div>
  )
}

/** Decorative pattern of offset bricks echoing the logo mark. */
function BrickField() {
  const rows = 9
  return (
    <svg
      aria-hidden="true"
      className="pointer-events-none absolute inset-x-0 top-24 h-[55%] w-full opacity-[0.55]"
      viewBox="0 0 400 300"
      preserveAspectRatio="xMidYMid slice"
    >
      {Array.from({ length: rows }, (_, r) =>
        Array.from({ length: 7 }, (_, c) => {
          const x = c * 62 + (r % 2) * 31 - 20
          const y = r * 34
          const strength = Math.max(0, 1 - Math.hypot(c - 5, r - 1) / 6.5)
          return (
            <rect
              key={`${r}-${c}`}
              x={x}
              y={y}
              width="56"
              height="28"
              rx="5"
              className="fill-primary"
              fillOpacity={0.04 + strength * 0.32}
            />
          )
        })
      )}
    </svg>
  )
}
