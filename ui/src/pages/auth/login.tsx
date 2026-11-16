import { useMutation } from "@tanstack/react-query"
import { useState, type FormEvent } from "react"
import { Link, useNavigate, useSearchParams } from "react-router"

import { AuthLayout } from "@/pages/auth/auth-layout"
import { Button } from "@/components/ui/button"
import {
  Field,
  FieldError,
  FieldGroup,
  FieldLabel,
} from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Spinner } from "@/components/ui/spinner"
import { api } from "@/lib/api"
import { qk, queryClient } from "@/lib/query"

export default function LoginPage() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const [username, setUsername] = useState("")
  const [password, setPassword] = useState("")
  const login = useMutation({
    mutationFn: () => api.post("/api/auth/login", { username, password }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: qk.me })
      const next = params.get("next")
      navigate(next && next.startsWith("/") ? next : "/", { replace: true })
    },
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    login.mutate()
  }
  return (
    <AuthLayout title="Sign in" subtitle="Welcome back to your workspace.">
      <form onSubmit={submit} className="flex flex-col gap-5">
        <FieldGroup>
          <Field>
            <FieldLabel htmlFor="username">Username</FieldLabel>
            <Input
              id="username"
              autoComplete="username"
              autoFocus
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
            />
          </Field>
          <Field data-invalid={login.isError || undefined}>
            <FieldLabel htmlFor="password">Password</FieldLabel>
            <Input
              id="password"
              type="password"
              autoComplete="current-password"
              required
              aria-invalid={login.isError || undefined}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            {login.error ? (
              <FieldError>{login.error.message}</FieldError>
            ) : null}
          </Field>
        </FieldGroup>
        <Button type="submit" size="lg" disabled={login.isPending}>
          {login.isPending ? <Spinner data-icon="inline-start" /> : null}
          Sign in
        </Button>
        <p className="text-center text-xs text-muted-foreground">
          New here?{" "}
          <Link
            to="/signup"
            className="font-medium text-primary hover:underline"
          >
            Create an account
          </Link>
        </p>
      </form>
    </AuthLayout>
  )
}
