import { useQuery } from "@tanstack/react-query"
import { useState } from "react"
import { Link } from "react-router"

import { Field, FieldDescription, FieldLabel } from "@/components/ui/field"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { api, p } from "@/lib/api"
import { queries } from "@/lib/queries"
import { qk } from "@/lib/query"
import type { Environment } from "@/lib/types"

export type MachineLabel = "notebook" | "runner" | "serving"

export interface ComputeValue {
  type: "serverless" | "machine"
  size: string
  machine_id: string | null
}

const DEFAULT_COMPUTE: ComputeValue = {
  type: "serverless",
  size: "small",
  machine_id: null,
}
const FALLBACK_SIZES = [
  { name: "small", cpu: 1, memory_mb: 2048 },
  { name: "medium", cpu: 2, memory_mb: 4096 },
  { name: "large", cpu: 4, memory_mb: 8192 },
]
const LIVE = new Set(["online", "busy"])

/**
 * Where a workload runs. What the user picked is stored; what is submitted is derived from it and from
 * what exists: a platform without serverless compute leaves only machines, and an unset or vanished
 * machine falls back to the first live one with the label the workload needs.
 */
export function useCompute(slug: string, label: MachineLabel) {
  const [picked, setPicked] = useState<ComputeValue>(DEFAULT_COMPUTE)
  const overview = useQuery(queries.compute(slug))
  const machines = (overview.data?.machines ?? []).filter(
    (m) => m.status !== "terminated" && m.labels.includes(label)
  )
  const serverless = overview.data ? overview.data.serverless_enabled : true
  const type = serverless ? picked.type : "machine"
  const kept = machines.some(
    (m) => m.id === picked.machine_id && LIVE.has(m.status)
  )
    ? picked.machine_id
    : null
  const value: ComputeValue = {
    type,
    size: picked.size,
    machine_id:
      type === "machine"
        ? (kept ?? machines.find((m) => LIVE.has(m.status))?.id ?? null)
        : null,
  }
  return {
    slug,
    label,
    value,
    onChange: setPicked,
    machines,
    serverless,
    sizes: overview.data?.sizes ?? FALLBACK_SIZES,
    /** false while a machine is needed and none is chosen */
    complete: value.type === "serverless" || value.machine_id !== null,
  }
}

export type ComputeChoice = ReturnType<typeof useCompute>

export function computePayload(value: ComputeValue) {
  return value.type === "machine"
    ? { type: "machine", size: value.size, machine_id: value.machine_id }
    : { type: "serverless", size: value.size }
}

/** Compute type, machine and size fields for a form; state lives in useCompute. */
export function ComputeFields({ choice }: { choice: ComputeChoice }) {
  const { slug, label, value, onChange, machines, serverless, sizes } = choice
  return (
    <>
      <Field>
        <FieldLabel>Compute</FieldLabel>
        <ToggleGroup
          type="single"
          variant="outline"
          value={value.type}
          onValueChange={(type) =>
            type
              ? onChange({ ...value, type: type as ComputeValue["type"] })
              : undefined
          }
          className="w-full"
        >
          <ToggleGroupItem
            value="serverless"
            className="flex-1"
            disabled={!serverless}
          >
            Serverless
          </ToggleGroupItem>
          <ToggleGroupItem value="machine" className="flex-1">
            Machine
          </ToggleGroupItem>
        </ToggleGroup>
        {serverless ? null : (
          <FieldDescription>
            Serverless compute is not set up on this platform, so work runs on
            your machines.
          </FieldDescription>
        )}
      </Field>
      {value.type === "machine" ? (
        <Field data-invalid={machines.length === 0 || undefined}>
          <FieldLabel htmlFor="compute-machine">Machine</FieldLabel>
          <Select
            value={value.machine_id ?? ""}
            onValueChange={(id) => onChange({ ...value, machine_id: id })}
          >
            <SelectTrigger
              id="compute-machine"
              className="w-full"
              aria-invalid={machines.length === 0 || undefined}
            >
              <SelectValue
                placeholder={
                  machines.length ? "Choose a machine" : "No machines yet"
                }
              />
            </SelectTrigger>
            <SelectContent>
              <SelectGroup>
                {machines.map((m) => (
                  <SelectItem
                    key={m.id}
                    value={m.id}
                    disabled={!LIVE.has(m.status)}
                  >
                    {m.name}
                    <span className="text-muted-foreground">· {m.status}</span>
                  </SelectItem>
                ))}
              </SelectGroup>
            </SelectContent>
          </Select>
          <FieldDescription>
            {machines.length
              ? `Machines with the ${label} label.`
              : `No machine has the ${label} label. `}
            {machines.length ? null : (
              <Link
                to={`/p/${slug}/compute?tab=machines`}
                className="text-primary underline-offset-2 hover:underline"
              >
                Add or label one
              </Link>
            )}
          </FieldDescription>
        </Field>
      ) : null}
      <Field>
        <FieldLabel>Size</FieldLabel>
        <ToggleGroup
          type="single"
          variant="outline"
          value={value.size}
          onValueChange={(size) =>
            size ? onChange({ ...value, size }) : undefined
          }
          className="w-full"
        >
          {sizes.map((size) => (
            <ToggleGroupItem
              key={size.name}
              value={size.name}
              className="h-auto flex-1 flex-col gap-0 py-1.5"
            >
              <span className="capitalize">{size.name}</span>
              <span className="text-[10px] font-normal text-muted-foreground">
                {size.cpu} CPU · {size.memory_mb / 1024} GB
              </span>
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
      </Field>
    </>
  )
}

export function EnvironmentField({
  slug,
  value,
  onChange,
}: {
  slug: string
  value: string
  onChange: (value: string) => void
}) {
  const envs = useQuery({
    queryKey: qk.environments(slug),
    queryFn: () => api.get<Environment[]>(p(slug, "/environments")),
  })
  return (
    <Field>
      <FieldLabel htmlFor="environment">Environment</FieldLabel>
      <Select value={value} onValueChange={onChange}>
        <SelectTrigger id="environment" className="w-full">
          <SelectValue placeholder="Choose an environment" />
        </SelectTrigger>
        <SelectContent>
          <SelectGroup>
            {(envs.data ?? []).map((env) => (
              <SelectItem
                key={env.id}
                value={env.name}
                disabled={env.status !== "ready"}
              >
                {env.name}
                {env.kind === "custom" ? (
                  <span className="text-muted-foreground"> · custom</span>
                ) : null}
                {env.status !== "ready" ? (
                  <span className="text-muted-foreground"> · {env.status}</span>
                ) : null}
              </SelectItem>
            ))}
          </SelectGroup>
        </SelectContent>
      </Select>
    </Field>
  )
}
