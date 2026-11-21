import { useNavigate } from "react-router"
import { Key01Icon } from "@hugeicons/core-free-icons"

import { CodeBlock } from "@/components/app/copy"
import { Icon } from "@/components/app/icon"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import type { Deployment } from "@/lib/types"

export function ApiKeyDialog({
  slug,
  created,
  onClose,
  title,
}: {
  slug: string
  created: { deployment: Deployment; api_key: string } | null
  onClose: () => void
  title?: string
}) {
  const navigate = useNavigate()
  const curl = created
    ? `curl -X POST ${created.deployment.url} \\\n  -H 'Authorization: Bearer ${created.api_key}' \\\n  -H 'Content-Type: application/json' \\\n  -d '{"dataframe_records": [{"feature": 1.0}]}'`
    : ""
  return (
    <Dialog
      open={created !== null}
      onOpenChange={(open) => (open ? undefined : onClose())}
    >
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>
            {title ??
              `${created?.deployment.name ?? "The endpoint"} is deploying`}
          </DialogTitle>
          <DialogDescription>
            Callers need this API key. It is shown once; rotate it from the
            endpoint page if it leaks.
          </DialogDescription>
        </DialogHeader>
        <Alert>
          <Icon icon={Key01Icon} />
          <AlertTitle>API key</AlertTitle>
          <AlertDescription>
            <CodeBlock code={created?.api_key ?? ""} className="mt-1 w-full" />
          </AlertDescription>
        </Alert>
        <CodeBlock code={curl} />
        <DialogFooter>
          <Button
            onClick={() => {
              const name = created?.deployment.name
              onClose()
              if (name) navigate(`/p/${slug}/serving/${name}`)
            }}
          >
            Open endpoint
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
