import { memo, useMemo } from "react"
import DOMPurify from "dompurify"
import { marked } from "marked"

import { ansiToHtml } from "@/lib/ansi"
import { prettyJson } from "@/lib/format"
import type { NotebookOutput } from "@/lib/types"
import { cn } from "@/lib/utils"

const asText = (value: unknown) =>
  Array.isArray(value) ? value.join("") : typeof value === "string" ? value : ""

export function renderMarkdown(source: string): string {
  return DOMPurify.sanitize(
    marked.parse(source, { async: false, gfm: true, breaks: false }) as string
  )
}

/** Kernel HTML (pandas tables, plotting libraries) is sanitised: no scripts or event handlers. */
function sanitizeHtml(html: string): string {
  return DOMPurify.sanitize(html, {
    ADD_ATTR: ["target"],
    FORBID_TAGS: ["style", "form", "input", "button"],
  })
}

function Stream({ output }: { output: NotebookOutput }) {
  const html = useMemo(() => ansiToHtml(asText(output.text)), [output.text])
  return (
    <pre
      className={cn(
        "font-mono text-[12px] leading-[1.55] break-words whitespace-pre-wrap",
        output.name === "stderr" &&
          "rounded-sm bg-warning/8 px-1.5 text-foreground/90"
      )}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  )
}

function ErrorOutput({ output }: { output: NotebookOutput }) {
  const html = useMemo(
    () => ansiToHtml((output.traceback ?? []).join("\n")),
    [output.traceback]
  )
  return (
    <div className="flex flex-col gap-1.5 rounded-md border border-destructive/25 bg-destructive/5 p-2.5">
      <div className="font-mono text-[12px] font-semibold text-destructive">
        {output.ename}: <span className="font-normal">{output.evalue}</span>
      </div>
      {html ? (
        <pre
          className="max-h-80 scrollbar-thin overflow-auto font-mono text-[11.5px] leading-[1.5] whitespace-pre"
          dangerouslySetInnerHTML={{ __html: html }}
        />
      ) : null}
    </div>
  )
}

/** Jupyter sends the intended display size for HiDPI ("retina") figures in the output metadata. */
function imageSize(
  metadata: Record<string, unknown> | undefined,
  mime: string
) {
  const meta = metadata?.[mime] as
    { width?: number; height?: number } | undefined
  return { width: meta?.width, height: meta?.height }
}

function MimeBundle({
  data,
  metadata,
}: {
  data: Record<string, unknown>
  metadata?: Record<string, unknown>
}) {
  if ("application/vnd.jupyter.widget-view+json" in data) {
    return (
      <p className="text-xs text-muted-foreground italic">
        Interactive widget output. Open the server in JupyterLab to interact
        with it.
      </p>
    )
  }
  if ("text/html" in data) {
    return <HtmlOutput html={asText(data["text/html"])} />
  }
  for (const mime of ["image/png", "image/jpeg", "image/gif"]) {
    if (mime in data) {
      return (
        <img
          alt="Cell output"
          className="h-auto max-w-full rounded-sm bg-white"
          {...imageSize(metadata, mime)}
          src={`data:${mime};base64,${asText(data[mime]).trim()}`}
        />
      )
    }
  }
  if ("image/svg+xml" in data) {
    const svg = asText(data["image/svg+xml"])
    return (
      <img
        alt="Cell output"
        className="max-w-full rounded-sm bg-white"
        src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`}
      />
    )
  }
  if ("text/markdown" in data) {
    return (
      <div
        className="nb-prose"
        dangerouslySetInnerHTML={{
          __html: renderMarkdown(asText(data["text/markdown"])),
        }}
      />
    )
  }
  if ("application/json" in data) {
    return (
      <pre className="font-mono text-[12px]">
        {prettyJson(data["application/json"])}
      </pre>
    )
  }
  if ("text/plain" in data) {
    return (
      <pre
        className="font-mono text-[12px] leading-[1.55] break-words whitespace-pre-wrap"
        dangerouslySetInnerHTML={{
          __html: ansiToHtml(asText(data["text/plain"])),
        }}
      />
    )
  }
  return (
    <p className="text-xs text-muted-foreground">
      Output type not supported: {Object.keys(data).join(", ")}
    </p>
  )
}

function HtmlOutput({ html }: { html: string }) {
  const clean = useMemo(() => sanitizeHtml(html), [html])
  return (
    <div
      className="nb-output scrollbar-thin overflow-x-auto"
      dangerouslySetInnerHTML={{ __html: clean }}
    />
  )
}

export const CellOutputs = memo(function CellOutputs({
  outputs,
}: {
  outputs: NotebookOutput[]
}) {
  return (
    <div className="flex min-w-0 flex-col gap-2">
      {outputs.map((output, i) => {
        switch (output.output_type) {
          case "stream":
            return <Stream key={i} output={output} />
          case "error":
            return <ErrorOutput key={i} output={output} />
          default:
            return output.data ? (
              <MimeBundle
                key={i}
                data={output.data}
                metadata={output.metadata}
              />
            ) : null
        }
      })}
    </div>
  )
})
