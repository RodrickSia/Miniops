import { useMutation } from "@tanstack/react-query"
import { useState, type FormEvent } from "react"
import { Link, useNavigate } from "react-router"

import { AuthLayout } from "@/pages/auth/auth-layout"
import { Button } from "@/components/ui/button"
import {
  Field,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
} from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Spinner } from "@/components/ui/spinner"
import { api } from "@/lib/api"
import { qk, queryClient } from "@/lib/query"

export default function SignupPage() {
  const navigate = useNavigate()
  const [form, setForm] = useState({
    username: "",
    display_name: "",
    password: "",
  })
  const signup = useMutation({
    mutationFn: () => api.post("/api/auth/signup", form),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: qk.me })
      navigate("/projects?new=1", { replace: true })
    },
  })
  const set =
    (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
      setForm((f) => ({ ...f, [key]: e.target.value }))
  const submit = (event: FormEvent) => {
    event.preventDefault()
    signup.mutate()
  }
  return (
    <AuthLayout
      title="Create your account"
      subtitle="The first account becomes the organization admin."
    >
      <form onSubmit={submit} className="flex flex-col gap-5">
        <FieldGroup>
          <Field>
            <FieldLabel htmlFor="username">Username</FieldLabel>
            <Input
              id="username"
              autoComplete="username"
              autoFocus
              required
              value={form.username}
              onChange={set("username")}
            />
            <FieldDescription>
              Lowercase letters, digits, dots, dashes or underscores.
            </FieldDescription>
          </Field>
          <Field>
            <FieldLabel htmlFor="display_name">Display name</FieldLabel>
            <Input
              id="display_name"
              autoComplete="name"
              value={form.display_name}
              onChange={set("display_name")}
            />
          </Field>
          <Field data-invalid={signup.isError || undefined}>
            <FieldLabel htmlFor="password">Password</FieldLabel>
            <Input
              id="password"
              type="password"
              autoComplete="new-password"
              minLength={8}
              required
              aria-invalid={signup.isError || undefined}
              value={form.password}
              onChange={set("password")}
            />
            {signup.error ? (
              <FieldError>{signup.error.message}</FieldError>
            ) : (
              <FieldDescription>At least 8 characters.</FieldDescription>
            )}
          </Field>
        </FieldGroup>
        <Button type="submit" size="lg" disabled={signup.isPending}>
          {signup.isPending ? <Spinner data-icon="inline-start" /> : null}
          Create account
        </Button>
        <p className="text-center text-xs text-muted-foreground">
          Already have an account?{" "}
          <Link
            to="/login"
            className="font-medium text-primary hover:underline"
          >
            Sign in
          </Link>
        </p>
      </form>
    </AuthLayout>
  )
}
