import { useMutation, useQuery } from "@tanstack/react-query"
import { useMemo, useRef, useState, type FormEvent } from "react"
import { Link, useNavigate, useSearchParams } from "react-router"
import { toast } from "sonner"
import {
  ArrowRight01Icon,
  Delete02Icon,
  Download04Icon,
  Folder01Icon,
  FolderAddIcon,
  FolderOpenIcon,
  MoreHorizontalIcon,
  Notebook01Icon,
  PencilEdit02Icon,
  Upload04Icon,
  FileAddIcon,
} from "@hugeicons/core-free-icons"

import { Icon } from "@/components/app/icon"
import { PageHeader } from "@/components/app/page"
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/app/states"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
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
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Field,
  FieldError,
  FieldGroup,
  FieldLabel,
} from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Spinner } from "@/components/ui/spinner"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { api, p } from "@/lib/api"
import { timeAgo } from "@/lib/format"
import { useProject } from "@/lib/project"
import { qk, queryClient } from "@/lib/query"
import type { WorkspaceItem, WorkspaceItemDetail } from "@/lib/types"
import { cn } from "@/lib/utils"

type DialogState =
  | { kind: "notebook" | "folder" }
  | { kind: "rename"; item: WorkspaceItem }
  | null

export default function WorkspacePage() {
  const { slug } = useProject()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const folderId = params.get("folder")
  const items = useQuery({
    queryKey: qk.workspace(slug),
    queryFn: () => api.get<WorkspaceItem[]>(p(slug, "/workspace")),
  })
  const [dialog, setDialog] = useState<DialogState>(() =>
    params.get("new") === "notebook" ? { kind: "notebook" } : null
  )
  const [deleting, setDeleting] = useState<WorkspaceItem | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)

  const byId = useMemo(
    () => new Map((items.data ?? []).map((i) => [i.id, i])),
    [items.data]
  )
  const children = useMemo(
    () =>
      (items.data ?? [])
        .filter((i) => i.parent_id === folderId)
        .toSorted((a, b) =>
          a.type === b.type
            ? a.name.localeCompare(b.name)
            : a.type === "folder"
              ? -1
              : 1
        ),
    [items.data, folderId]
  )
  const trail = useMemo(() => {
    const path: WorkspaceItem[] = []
    let current = folderId ? byId.get(folderId) : undefined
    while (current && path.length < 20) {
      path.unshift(current)
      current = current.parent_id ? byId.get(current.parent_id) : undefined
    }
    return path
  }, [byId, folderId])

  const openFolder = (id: string | null) => setParams(id ? { folder: id } : {})
  const invalidate = () =>
    queryClient.invalidateQueries({ queryKey: qk.workspace(slug) })

  const remove = useMutation({
    mutationFn: (item: WorkspaceItem) =>
      api.delete(p(slug, `/workspace/${item.id}`)),
    onSuccess: () => {
      void invalidate()
      setDeleting(null)
    },
    onError: (error) => toast.error(error.message),
  })
  const importNotebook = useMutation({
    mutationFn: (file: File) => {
      const form = new FormData()
      form.append("file", file)
      if (folderId) form.append("parent_id", folderId)
      return api.upload<WorkspaceItemDetail>(p(slug, "/workspace/import"), form)
    },
    onSuccess: (item) => {
      void invalidate()
      navigate(`/p/${slug}/notebooks/${item.id}`)
    },
    onError: (error) => toast.error(error.message),
  })

  return (
    <>
      <PageHeader
        title="Workspace"
        description="Notebooks and folders shared by everyone in this project."
        actions={
          <>
            <input
              ref={fileInput}
              type="file"
              accept=".ipynb,application/json"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0]
                if (file) importNotebook.mutate(file)
                e.target.value = ""
              }}
            />
            <Button
              variant="outline"
              onClick={() => fileInput.current?.click()}
              disabled={importNotebook.isPending}
            >
              {importNotebook.isPending ? (
                <Spinner data-icon="inline-start" />
              ) : (
                <Icon icon={Upload04Icon} data-icon="inline-start" />
              )}
              Import
            </Button>
            <Button
              variant="outline"
              onClick={() => setDialog({ kind: "folder" })}
            >
              <Icon icon={FolderAddIcon} data-icon="inline-start" />
              Folder
            </Button>
            <Button onClick={() => setDialog({ kind: "notebook" })}>
              <Icon icon={FileAddIcon} data-icon="inline-start" />
              Notebook
            </Button>
          </>
        }
      />
      <div className="flex flex-col gap-3 px-6 py-5">
        <nav
          aria-label="Folder path"
          className="flex items-center gap-1 text-[13px]"
        >
          <button
            type="button"
            onClick={() => openFolder(null)}
            className={cn(
              "rounded px-1 py-0.5 hover:bg-muted",
              trail.length === 0 ? "font-medium" : "text-muted-foreground"
            )}
          >
            Workspace
          </button>
          {trail.map((folder, i) => (
            <span key={folder.id} className="flex items-center gap-1">
              <Icon
                icon={ArrowRight01Icon}
                className="size-3 text-muted-foreground"
              />
              <button
                type="button"
                onClick={() => openFolder(folder.id)}
                className={cn(
                  "rounded px-1 py-0.5 hover:bg-muted",
                  i === trail.length - 1
                    ? "font-medium"
                    : "text-muted-foreground"
                )}
              >
                {folder.name}
              </button>
            </span>
          ))}
        </nav>
        {items.isPending ? (
          <LoadingRows rows={5} />
        ) : items.error ? (
          <ErrorBlock error={items.error} />
        ) : children.length === 0 ? (
          <EmptyBlock
            icon={FolderOpenIcon}
            title={folderId ? "This folder is empty" : "No notebooks yet"}
            description="Create a notebook, or import an .ipynb file from your computer."
          >
            <Button onClick={() => setDialog({ kind: "notebook" })}>
              Create notebook
            </Button>
          </EmptyBlock>
        ) : (
          <div className="overflow-hidden rounded-lg border bg-card">
            <Table>
              <TableHeader>
                <TableRow className="bg-muted/40 hover:bg-muted/40">
                  <TableHead>Name</TableHead>
                  <TableHead>Type</TableHead>
                  <TableHead>Modified</TableHead>
                  <TableHead className="w-10">
                    <span className="sr-only">Actions</span>
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {children.map((item) => (
                  <TableRow key={item.id} className="group">
                    <TableCell>
                      {item.type === "folder" ? (
                        <button
                          type="button"
                          onClick={() => openFolder(item.id)}
                          className="flex items-center gap-2.5 font-medium group-hover:text-primary"
                        >
                          <Icon
                            icon={Folder01Icon}
                            className="size-4 text-muted-foreground"
                          />
                          {item.name}
                        </button>
                      ) : (
                        <Link
                          to={`/p/${slug}/notebooks/${item.id}`}
                          className="flex items-center gap-2.5 font-medium group-hover:text-primary"
                        >
                          <Icon
                            icon={Notebook01Icon}
                            className="size-4 text-primary"
                          />
                          {item.name}
                        </Link>
                      )}
                    </TableCell>
                    <TableCell className="text-muted-foreground capitalize">
                      {item.type}
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {timeAgo(item.updated_at)}
                    </TableCell>
                    <TableCell>
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <Button
                            variant="ghost"
                            size="icon-sm"
                            aria-label={`Actions for ${item.name}`}
                          >
                            <Icon icon={MoreHorizontalIcon} />
                          </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end" className="w-44">
                          <DropdownMenuGroup>
                            <DropdownMenuItem
                              onSelect={() =>
                                setDialog({ kind: "rename", item })
                              }
                            >
                              <Icon icon={PencilEdit02Icon} />
                              Rename
                            </DropdownMenuItem>
                            {item.type === "notebook" ? (
                              <DropdownMenuItem asChild>
                                <a
                                  href={p(slug, `/workspace/${item.id}/export`)}
                                  download
                                >
                                  <Icon icon={Download04Icon} />
                                  Export .ipynb
                                </a>
                              </DropdownMenuItem>
                            ) : null}
                          </DropdownMenuGroup>
                          <DropdownMenuSeparator />
                          <DropdownMenuGroup>
                            <DropdownMenuItem
                              variant="destructive"
                              onSelect={() => setDeleting(item)}
                            >
                              <Icon icon={Delete02Icon} />
                              Delete
                            </DropdownMenuItem>
                          </DropdownMenuGroup>
                        </DropdownMenuContent>
                      </DropdownMenu>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </div>

      <ItemDialog
        slug={slug}
        state={dialog}
        parentId={folderId}
        onClose={() => {
          setDialog(null)
          if (params.get("new"))
            setParams(folderId ? { folder: folderId } : {}, { replace: true })
        }}
        onCreated={(item) =>
          item.type === "notebook"
            ? navigate(`/p/${slug}/notebooks/${item.id}`)
            : undefined
        }
      />
      <AlertDialog
        open={deleting !== null}
        onOpenChange={(open) => (open ? undefined : setDeleting(null))}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete {deleting?.name}?</AlertDialogTitle>
            <AlertDialogDescription>
              {deleting?.type === "folder"
                ? "The folder and everything inside it will be deleted. This cannot be undone."
                : "The notebook and its outputs will be deleted. This cannot be undone."}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              onClick={() => deleting && remove.mutate(deleting)}
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}

function ItemDialog({
  slug,
  state,
  parentId,
  onClose,
  onCreated,
}: {
  slug: string
  state: DialogState
  parentId: string | null
  onClose: () => void
  onCreated: (item: WorkspaceItem) => void
}) {
  const open = state !== null
  const rename = state?.kind === "rename" ? state.item : null
  return (
    <Dialog
      open={open}
      onOpenChange={(value) => (value ? undefined : onClose())}
    >
      <DialogContent className="sm:max-w-md">
        {open ? (
          <ItemForm
            key={rename?.id ?? state.kind}
            slug={slug}
            kind={rename ? rename.type : (state.kind as "notebook" | "folder")}
            rename={rename}
            parentId={parentId}
            onClose={onClose}
            onCreated={onCreated}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  )
}

function ItemForm({
  slug,
  kind,
  rename,
  parentId,
  onClose,
  onCreated,
}: {
  slug: string
  kind: "notebook" | "folder"
  rename: WorkspaceItem | null
  parentId: string | null
  onClose: () => void
  onCreated: (item: WorkspaceItem) => void
}) {
  const [name, setName] = useState(
    rename?.name ?? (kind === "notebook" ? "Untitled notebook" : "")
  )
  const save = useMutation({
    mutationFn: () =>
      rename
        ? api.patch<WorkspaceItem>(p(slug, `/workspace/${rename.id}`), { name })
        : api.post<WorkspaceItem>(p(slug, "/workspace"), {
            type: kind,
            name,
            parent_id: parentId,
          }),
    onSuccess: async (item) => {
      await queryClient.invalidateQueries({ queryKey: qk.workspace(slug) })
      onClose()
      if (!rename) onCreated(item)
    },
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    save.mutate()
  }
  const title = rename
    ? `Rename ${rename.type}`
    : kind === "notebook"
      ? "New notebook"
      : "New folder"
  return (
    <form onSubmit={submit} className="flex flex-col gap-5">
      <DialogHeader>
        <DialogTitle>{title}</DialogTitle>
        <DialogDescription>
          {rename
            ? "Everyone in the project sees the new name."
            : "Created in the current folder."}
        </DialogDescription>
      </DialogHeader>
      <FieldGroup>
        <Field data-invalid={save.isError || undefined}>
          <FieldLabel htmlFor="item-name">Name</FieldLabel>
          <Input
            id="item-name"
            autoFocus
            required
            value={name}
            onFocus={(e) => e.currentTarget.select()}
            onChange={(e) => setName(e.target.value)}
          />
          {save.error ? <FieldError>{save.error.message}</FieldError> : null}
        </Field>
      </FieldGroup>
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending ? <Spinner data-icon="inline-start" /> : null}
          {rename ? "Rename" : "Create"}
        </Button>
      </DialogFooter>
    </form>
  )
}
