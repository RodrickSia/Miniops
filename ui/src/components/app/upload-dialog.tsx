import { useMutation, useQuery } from "@tanstack/react-query"
import { useState, type FormEvent } from "react"
import { useNavigate } from "react-router"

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
import { Input } from "@/components/ui/input"
import { Spinner } from "@/components/ui/spinner"
import { Textarea } from "@/components/ui/textarea"
import { p } from "@/lib/api"
import { bytes } from "@/lib/format"
import { queries } from "@/lib/queries"
import { queryClient } from "@/lib/query"
import type { DatasetVersion } from "@/lib/types"

export function UploadDialog({
  slug,
  open,
  onOpenChange,
  dataset,
}: {
  slug: string
  open: boolean
  onOpenChange: (open: boolean) => void
  dataset?: { name: string; description: string }
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        {open ? (
          <UploadForm
            slug={slug}
            dataset={dataset}
            onClose={() => onOpenChange(false)}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  )
}

function UploadForm({
  slug,
  dataset,
  onClose,
}: {
  slug: string
  dataset?: { name: string; description: string }
  onClose: () => void
}) {
  const navigate = useNavigate()
  const datasets = useQuery(queries.datasets(slug))
  const [file, setFile] = useState<File | null>(null)
  const [name, setName] = useState(dataset?.name ?? "")
  const [description, setDescription] = useState(dataset?.description ?? "")
  const [message, setMessage] = useState("")
  const [progress, setProgress] = useState<number | null>(null)
  const upload = useMutation({
    mutationFn: async () => {
      if (!file) throw new Error("Choose a file to upload.")
      const form = new FormData()
      form.append("file", file)
      form.append("name", name)
      form.append("description", description)
      form.append("message", message)
      return uploadWithProgress<DatasetVersion>(
        p(slug, "/datasets"),
        form,
        setProgress
      )
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["datasets", slug] })
      await queryClient.invalidateQueries({ queryKey: ["dataset", slug, name] })
      onClose()
      navigate(`/p/${slug}/data/${name}`)
    },
    onSettled: () => setProgress(null),
  })
  const pickFile = (f: File | null) => {
    setFile(f)
    if (f && !name && !dataset) {
      setName(
        f.name
          .replace(/\.[^.]+$/, "")
          .toLowerCase()
          .replace(/[^a-z0-9_-]+/g, "-")
          .replace(/^-+|-+$/g, "")
          .slice(0, 64)
      )
    }
  }
  const submit = (event: FormEvent) => {
    event.preventDefault()
    upload.mutate()
  }
  return (
    <form onSubmit={submit} className="flex flex-col gap-5">
      <DialogHeader>
        <DialogTitle>
          {dataset ? `New version of ${dataset.name}` : "Upload data"}
        </DialogTitle>
        <DialogDescription>
          Files are content-addressed by MD5: uploading identical content again
          does not create a version.
        </DialogDescription>
      </DialogHeader>
      <FieldGroup>
        <Field>
          <FieldLabel htmlFor="dataset-file">File</FieldLabel>
          <Input
            id="dataset-file"
            type="file"
            required
            onChange={(e) => pickFile(e.target.files?.[0] ?? null)}
          />
          {file ? (
            <FieldDescription>{bytes(file.size)}</FieldDescription>
          ) : null}
        </Field>
        {dataset ? null : (
          <Field>
            <FieldLabel htmlFor="dataset-name">Dataset</FieldLabel>
            <Input
              id="dataset-name"
              required
              list="dataset-names"
              pattern="[a-z0-9][a-z0-9_-]{2,63}"
              value={name}
              onChange={(e) => setName(e.target.value.toLowerCase())}
            />
            <datalist id="dataset-names">
              {(datasets.data ?? []).map((ds) => (
                <option key={ds.id} value={ds.name} />
              ))}
            </datalist>
            <FieldDescription>
              An existing name adds a version; a new name creates the dataset.
            </FieldDescription>
          </Field>
        )}
        {dataset ? null : (
          <Field>
            <FieldLabel htmlFor="dataset-description">Description</FieldLabel>
            <Input
              id="dataset-description"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </Field>
        )}
        <Field data-invalid={upload.isError || undefined}>
          <FieldLabel htmlFor="dataset-message">What changed</FieldLabel>
          <Textarea
            id="dataset-message"
            rows={2}
            placeholder="Added November transactions"
            value={message}
            onChange={(e) => setMessage(e.target.value)}
          />
          {upload.error ? (
            <FieldError>{upload.error.message}</FieldError>
          ) : null}
        </Field>
      </FieldGroup>
      <DialogFooter className="items-center">
        {progress !== null ? (
          <span className="mr-auto text-xs text-muted-foreground tabular">
            Uploading {progress}%
          </span>
        ) : null}
        <Button type="button" variant="outline" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" disabled={upload.isPending}>
          {upload.isPending ? <Spinner data-icon="inline-start" /> : null}
          Upload
        </Button>
      </DialogFooter>
    </form>
  )
}

/** fetch() cannot report upload progress; XMLHttpRequest can. */
function uploadWithProgress<T>(
  url: string,
  form: FormData,
  onProgress: (pct: number) => void
): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open("POST", url)
    xhr.withCredentials = true
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable)
        onProgress(Math.round((event.loaded / event.total) * 100))
    }
    xhr.onload = () => {
      let data: unknown
      try {
        data = JSON.parse(xhr.responseText)
      } catch {
        data = xhr.responseText
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data as T)
      else {
        const detail =
          data && typeof data === "object" && "detail" in data
            ? (data as { detail: unknown }).detail
            : data
        reject(
          new Error(
            typeof detail === "string"
              ? detail
              : `Upload failed (${xhr.status})`
          )
        )
      }
    }
    xhr.onerror = () =>
      reject(new Error("The upload failed. Check your connection."))
    xhr.send(form)
  })
}
