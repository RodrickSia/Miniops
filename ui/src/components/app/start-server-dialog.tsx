import { useMutation } from "@tanstack/react-query"
import { useState, type FormEvent } from "react"

import {
  ComputeFields,
  computePayload,
  EnvironmentField,
  useCompute,
} from "@/components/app/compute-fields"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  Field,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
} from "@/components/ui/field"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Spinner } from "@/components/ui/spinner"
import { Textarea } from "@/components/ui/textarea"
import { api, p } from "@/lib/api"
import { qk, queryClient } from "@/lib/query"
import type { NotebookServer } from "@/lib/types"

const IDLE_OPTIONS = [
  { value: "30", label: "30 minutes" },
  { value: "60", label: "1 hour" },
  { value: "120", label: "2 hours" },
  { value: "240", label: "4 hours" },
  { value: "480", label: "8 hours" },
]

export function StartServerDialog({
  slug,
  open,
  onOpenChange,
  onStarted,
}: {
  slug: string
  open: boolean
  onOpenChange: (open: boolean) => void
  onStarted?: (server: NotebookServer) => void
}) {
  const compute = useCompute(slug, "notebook")
  const [environment, setEnvironment] = useState("py311-sklearn")
  const [requirements, setRequirements] = useState("")
  const [idle, setIdle] = useState("60")
  const start = useMutation({
    mutationFn: () =>
      api.post<NotebookServer>(p(slug, "/notebook-servers"), {
        environment,
        compute: computePayload(compute.value),
        requirements,
        idle_timeout_minutes: Number(idle),
      }),
    onSuccess: async (server) => {
      await queryClient.invalidateQueries({ queryKey: qk.servers(slug) })
      onStarted?.(server)
      onOpenChange(false)
    },
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    start.mutate()
  }
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <form onSubmit={submit} className="flex flex-col gap-5">
          <DialogHeader>
            <DialogTitle>Start a notebook server</DialogTitle>
            <DialogDescription>
              A JupyterLab kernel with your environment. It stops by itself
              after the idle timeout; files in /workspace persist.
            </DialogDescription>
          </DialogHeader>
          <FieldGroup>
            <ComputeFields choice={compute} />
            <EnvironmentField
              slug={slug}
              value={environment}
              onChange={setEnvironment}
            />
            <Field>
              <FieldLabel htmlFor="server-requirements">
                Extra packages
              </FieldLabel>
              <Textarea
                id="server-requirements"
                rows={3}
                className="font-mono text-xs"
                placeholder={"xgboost==2.1.4\nlightgbm"}
                value={requirements}
                onChange={(e) => setRequirements(e.target.value)}
              />
              <FieldDescription>
                Installed with pip when the server starts. You can also run %pip
                in a cell.
              </FieldDescription>
            </Field>
            <Field>
              <FieldLabel htmlFor="server-idle">Stop after idle for</FieldLabel>
              <Select value={idle} onValueChange={setIdle}>
                <SelectTrigger id="server-idle" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    {IDLE_OPTIONS.map((o) => (
                      <SelectItem key={o.value} value={o.value}>
                        {o.label}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
            </Field>
            {start.error ? (
              <FieldError>{start.error.message}</FieldError>
            ) : null}
          </FieldGroup>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={start.isPending || !compute.complete}
            >
              {start.isPending ? <Spinner data-icon="inline-start" /> : null}
              Start server
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
