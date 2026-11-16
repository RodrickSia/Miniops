import { Link } from "react-router"

import { Button } from "@/components/ui/button"

export default function NotFoundPage() {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-3 p-10 text-center">
      <p className="font-mono text-sm text-muted-foreground">404</p>
      <h1 className="text-lg font-semibold">Nothing lives at this address</h1>
      <Button asChild variant="outline">
        <Link to="/">Go to your workspace</Link>
      </Button>
    </div>
  )
}
