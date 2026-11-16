import { useMutation, useQuery } from "@tanstack/react-query"
import { useState, type FormEvent } from "react"
import { Add01Icon, Delete02Icon, Key01Icon } from "@hugeicons/core-free-icons"

import { CodeBlock } from "@/components/app/copy"
import { Icon } from "@/components/app/icon"
import { PageBody, PageHeader } from "@/components/app/page"
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/app/states"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { api } from "@/lib/api"
import { timeAgo } from "@/lib/format"
import { qk, queryClient } from "@/lib/query"
import type { ApiToken } from "@/lib/types"

export default function TokensPage() {
  const tokens = useQuery({
    queryKey: qk.tokens,
    queryFn: () => api.get<ApiToken[]>("/api/tokens"),
  })
  const [name, setName] = useState("")
  const [created, setCreated] = useState<string | null>(null)
  const create = useMutation({
    mutationFn: () =>
      api.post<ApiToken & { token: string }>("/api/tokens", { name }),
    onSuccess: (token) => {
      setCreated(token.token)
      setName("")
      void queryClient.invalidateQueries({ queryKey: qk.tokens })
    },
  })
  const revoke = useMutation({
    mutationFn: (id: string) => api.delete(`/api/tokens/${id}`),
    onSuccess: () =>
      void queryClient.invalidateQueries({ queryKey: qk.tokens }),
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    create.mutate()
  }
  return (
    <>
      <PageHeader
        title="API tokens"
        description="Tokens let the mb CLI and CI pipelines act as you. Treat them like passwords."
      />
      <PageBody className="max-w-4xl">
        <form onSubmit={submit} className="flex items-end gap-2">
          <FieldGroup className="flex-1">
            <Field>
              <FieldLabel htmlFor="token-name">New token name</FieldLabel>
              <Input
                id="token-name"
                required
                placeholder="github-actions"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </Field>
          </FieldGroup>
          <Button type="submit" disabled={create.isPending}>
            <Icon icon={Add01Icon} data-icon="inline-start" />
            Create token
          </Button>
        </form>
        {created ? (
          <Alert>
            <Icon icon={Key01Icon} />
            <AlertTitle>
              Copy your token now. It will not be shown again.
            </AlertTitle>
            <AlertDescription className="flex flex-col gap-2">
              <CodeBlock code={created} />
              <span>
                Use it with{" "}
                <code className="font-mono">
                  mb login {window.location.origin} --token …
                </code>{" "}
                or set <code className="font-mono">MINIBRICKS_TOKEN</code> in
                CI.
              </span>
            </AlertDescription>
          </Alert>
        ) : null}
        {tokens.isPending ? (
          <LoadingRows rows={3} />
        ) : tokens.error ? (
          <ErrorBlock error={tokens.error} />
        ) : tokens.data.length === 0 ? (
          <EmptyBlock
            icon={Key01Icon}
            title="No API tokens"
            description="Create one for the CLI or your CI pipeline."
          />
        ) : (
          <div className="rounded-lg border bg-card">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Name</TableHead>
                  <TableHead>Token</TableHead>
                  <TableHead>Created</TableHead>
                  <TableHead>Last used</TableHead>
                  <TableHead className="w-10" />
                </TableRow>
              </TableHeader>
              <TableBody>
                {tokens.data.map((token) => (
                  <TableRow key={token.id}>
                    <TableCell className="font-medium">{token.name}</TableCell>
                    <TableCell className="font-mono text-xs text-muted-foreground">
                      {token.prefix}…
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {timeAgo(token.created_at)}
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {token.last_used_at
                        ? timeAgo(token.last_used_at)
                        : "Never"}
                    </TableCell>
                    <TableCell>
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        aria-label={`Revoke ${token.name}`}
                        onClick={() => revoke.mutate(token.id)}
                      >
                        <Icon icon={Delete02Icon} />
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </PageBody>
    </>
  )
}
