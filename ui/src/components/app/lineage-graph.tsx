import { memo, useMemo } from "react"
import { useNavigate } from "react-router"
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react"
import "@xyflow/react/dist/style.css"
import {
  CubeIcon,
  Database01Icon,
  Rocket01Icon,
  WorkflowSquare10Icon,
} from "@hugeicons/core-free-icons"

import { Icon, type IconSvgElement } from "@/components/app/icon"
import { StatusDot } from "@/components/app/status"
import type { Lineage, LineageNode } from "@/lib/types"
import { cn } from "@/lib/utils"

const COLUMN: Record<LineageNode["type"], number> = {
  dataset: 0,
  run: 1,
  model: 2,
  deployment: 3,
}
const ICONS: Record<LineageNode["type"], IconSvgElement> = {
  dataset: Database01Icon,
  run: WorkflowSquare10Icon,
  model: CubeIcon,
  deployment: Rocket01Icon,
}
const KIND: Record<LineageNode["type"], string> = {
  dataset: "Dataset",
  run: "Job run",
  model: "Model",
  deployment: "Endpoint",
}
const COL_WIDTH = 250
const ROW_HEIGHT = 74

type FlowData = { item: LineageNode; focus: boolean }

const LineageNodeView = memo(function LineageNodeView({
  data,
}: NodeProps<Node<FlowData>>) {
  const { item, focus } = data
  return (
    <div
      className={cn(
        "flex w-52 items-center gap-2.5 rounded-lg border bg-card px-3 py-2 shadow-xs transition-colors hover:border-ring/60",
        focus && "border-primary ring-2 ring-primary/15"
      )}
    >
      <Handle
        type="target"
        position={Position.Left}
        className="size-1.5! border-0! bg-border!"
      />
      <span className="flex size-7 shrink-0 items-center justify-center rounded-md bg-accent text-accent-foreground">
        <Icon icon={ICONS[item.type]} className="size-4" />
      </span>
      <span className="flex min-w-0 flex-col">
        <span className="text-[10px] font-medium tracking-wide text-muted-foreground uppercase">
          {KIND[item.type]}
        </span>
        <span className="truncate text-xs font-medium">{item.label}</span>
        {item.status ? (
          <StatusDot status={String(item.status)} className="text-[10px]" />
        ) : null}
      </span>
      <Handle
        type="source"
        position={Position.Right}
        className="size-1.5! border-0! bg-border!"
      />
    </div>
  )
})

const nodeTypes = { lineage: LineageNodeView }

/** Dataset version → job run → model version → endpoint, laid out in four columns. */
export function LineageGraph({
  slug,
  lineage,
  focusId,
  className,
}: {
  slug: string
  lineage: Lineage
  focusId?: string
  className?: string
}) {
  const navigate = useNavigate()
  const { nodes, edges } = useMemo(() => {
    const rows = [0, 0, 0, 0]
    const ordered = lineage.nodes.toSorted(
      (a, b) =>
        COLUMN[a.type] - COLUMN[b.type] || a.label.localeCompare(b.label)
    )
    const flowNodes: Node<FlowData>[] = ordered.map((item) => {
      const col = COLUMN[item.type]
      const row = rows[col]++
      return {
        id: item.id,
        type: "lineage",
        position: { x: col * COL_WIDTH, y: row * ROW_HEIGHT },
        data: { item, focus: item.id === focusId },
        draggable: false,
      }
    })
    // centre shorter columns against the tallest one
    const tallest = Math.max(...rows, 1)
    for (const node of flowNodes) {
      const col = COLUMN[node.data.item.type]
      node.position.y += ((tallest - rows[col]) * ROW_HEIGHT) / 2
    }
    const flowEdges: Edge[] = lineage.edges.map((e) => ({
      id: `${e.source}->${e.target}`,
      source: e.source,
      target: e.target,
      type: "smoothstep",
      markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14 },
      style: { strokeWidth: 1.4 },
    }))
    return { nodes: flowNodes, edges: flowEdges }
  }, [lineage, focusId])

  const open = (item: LineageNode) => {
    if (item.type === "dataset")
      navigate(
        `/p/${slug}/data/${String(item.dataset)}?version=${String(item.version)}`
      )
    else if (item.type === "run")
      navigate(`/p/${slug}/runs/${String(item.run_id)}`)
    else if (item.type === "model")
      navigate(`/p/${slug}/models/${String(item.model)}`)
    else navigate(`/p/${slug}/serving/${item.label}`)
  }

  return (
    <div
      className={cn(
        "h-96 overflow-hidden rounded-lg border bg-surface",
        className
      )}
    >
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.2, maxZoom: 1.1 }}
        minZoom={0.3}
        nodesConnectable={false}
        proOptions={{ hideAttribution: true }}
        onNodeClick={(_, node) => open((node.data as FlowData).item)}
      >
        <Background gap={16} size={1} />
        <Controls showInteractive={false} position="bottom-right" />
      </ReactFlow>
    </div>
  )
}
