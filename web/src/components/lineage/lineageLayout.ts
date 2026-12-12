import dagre from '@dagrejs/dagre'
import { MarkerType, type Edge } from '@xyflow/vue'
import type { LineageEdge, LineageGraph, LineageNode } from '@/api/v2'

export type LayoutPreset = 'erd' | 'star' | 'dag' | 'grid'
export type EdgeStyle = 'default' | 'smoothstep' | 'straight'
export type PointMap = Record<string, { x: number; y: number }>

export const NODE_W = 256

export function estimateNodeHeight(
  n: LineageNode,
  expandedMap: Record<string, boolean>,
  expandAllCols: boolean,
): number {
  const isExp = expandedMap[n.id] ?? expandAllCols
  if (!isExp || n.columns.length === 0) return 76
  const shown = Math.min(7, n.columns.length)
  const extraMore = n.columns.length > 7 ? 20 : 0
  return 78 + shown * 22 + extraMore
}

export function computeFlowTrace(focus: string | null, edges: LineageEdge[]): { up: Set<string>; down: Set<string> } {
  const up = new Set<string>()
  const down = new Set<string>()
  if (!focus) return { up, down }

  const walk = (dir: 'up' | 'down', targetSet: Set<string>) => {
    const stack = [focus]
    while (stack.length) {
      const cur = stack.pop()!
      for (const e of edges) {
        const next = dir === 'up' ? (e.to === cur ? e.from : null) : e.from === cur ? e.to : null
        if (next && next !== focus && !targetSet.has(next)) {
          targetSet.add(next)
          stack.push(next)
        }
      }
    }
  }
  walk('up', up)
  walk('down', down)
  return { up, down }
}

export function computeActiveCols(
  nodeId: string,
  focus: string | null,
  trace: { up: Set<string>; down: Set<string> },
  edges: LineageEdge[],
): string[] {
  if (!focus) return []
  const allowed = new Set([focus, ...trace.up, ...trace.down])
  const cols: string[] = []
  for (const e of edges) {
    if (e.from !== nodeId && e.to !== nodeId) continue
    if (!allowed.has(e.from) || !allowed.has(e.to)) continue
    for (const k of e.keys || []) {
      for (const part of k.split('&')) {
        for (const side of part.split('=')) {
          const clean = side.trim().replace(/^['"]|['"]$/g, '')
          if (clean) cols.push(clean)
        }
      }
    }
  }
  return cols
}

export function resolveOverlaps(
  positions: PointMap,
  list: LineageNode[],
  heightOf: (n: LineageNode) => number,
  pad = 28,
): PointMap {
  const rects = list.map((n) => {
    const p = positions[n.id] || { x: 0, y: 0 }
    return { id: n.id, x: p.x, y: p.y, w: NODE_W, h: heightOf(n) }
  })
  for (let iter = 0; iter < 18; iter++) {
    let moved = false
    for (let i = 0; i < rects.length; i++) {
      for (let j = i + 1; j < rects.length; j++) {
        const a = rects[i]!
        const b = rects[j]!
        const ox = Math.min(a.x + a.w + pad, b.x + b.w + pad) - Math.max(a.x, b.x)
        const oy = Math.min(a.y + a.h + pad, b.y + b.h + pad) - Math.max(a.y, b.y)
        if (ox > 0 && oy > 0) {
          moved = true
          if (oy <= ox) {
            const shift = Math.ceil(oy / 2) + 2
            a.y += a.y <= b.y ? -shift : shift
            b.y += a.y <= b.y ? shift : -shift
          } else {
            const shift = Math.ceil(ox / 2) + 2
            a.x += a.x <= b.x ? -shift : shift
            b.x += a.x <= b.x ? shift : -shift
          }
        }
      }
    }
    if (!moved) break
  }
  const out: PointMap = {}
  for (const r of rects) out[r.id] = { x: Math.round(r.x), y: Math.round(r.y) }
  return out
}

export function computeSmartPositions(
  list: LineageNode[],
  edges: LineageEdge[],
  opts: {
    layoutPreset: LayoutPreset
    direction: 'LR' | 'TB'
    focusFactId: string
    heightOf: (n: LineageNode) => number
  },
): PointMap {
  const visibleIds = new Set(list.map((n) => n.id))
  const { layoutPreset, direction, focusFactId, heightOf } = opts

  if (layoutPreset === 'grid') {
    const cols = Math.min(4, Math.max(2, Math.ceil(Math.sqrt(list.length))))
    const sorted = list
      .slice()
      .sort((a, b) => a.layer.localeCompare(b.layer) || a.label.localeCompare(b.label))
    const colY = new Array<number>(cols).fill(40)
    const out: PointMap = {}
    sorted.forEach((n, i) => {
      const c = i % cols
      out[n.id] = { x: 40 + c * (NODE_W + 64), y: colY[c] || 40 }
      colY[c] = (colY[c] || 40) + heightOf(n) + 42
    })
    return resolveOverlaps(out, list, heightOf, 30)
  }

  if (layoutPreset === 'star' && focusFactId) {
    const fact = list.find((n) => n.id === focusFactId)
    const stgs = list.filter((n) => n.layer === 'staging').sort((a, b) => a.label.localeCompare(b.label))
    const dims = list.filter((n) => n.layer === 'dimension').sort((a, b) => a.label.localeCompare(b.label))
    const out: PointMap = {}

    const leftH = stgs.reduce((s, n) => s + heightOf(n) + 44, 0)
    const rightH = dims.reduce((s, n) => s + heightOf(n) + 44, 0)
    const totalH = Math.max(leftH, rightH, 340)
    const centerX = stgs.length > 0 ? NODE_W + 170 : 60

    if (fact) {
      out[fact.id] = { x: centerX, y: Math.round((totalH - heightOf(fact)) / 2) + 30 }
    }
    let ly = Math.round((totalH - leftH) / 2) + 30
    for (const s of stgs) {
      out[s.id] = { x: 30, y: ly }
      ly += heightOf(s) + 44
    }
    let ry = Math.round((totalH - rightH) / 2) + 30
    for (const d of dims) {
      out[d.id] = { x: centerX + NODE_W + 190, y: ry }
      ry += heightOf(d) + 44
    }
    return resolveOverlaps(out, list, heightOf, 32)
  }

  const g = new dagre.graphlib.Graph()
  g.setDefaultEdgeLabel(() => ({}))
  g.setGraph({
    rankdir: direction,
    align: 'UL',
    nodesep: 46,
    ranksep: direction === 'LR' ? 165 : 110,
    edgesep: 28,
    marginx: 40,
    marginy: 40,
  })
  for (const n of list) g.setNode(n.id, { width: NODE_W, height: heightOf(n) + 18 })
  for (const e of edges) {
    if (visibleIds.has(e.from) && visibleIds.has(e.to)) g.setEdge(e.from, e.to)
  }
  dagre.layout(g)

  const out: PointMap = {}
  for (const n of list) {
    const pt = g.node(n.id)
    if (pt) {
      out[n.id] = {
        x: Math.round(pt.x - NODE_W / 2),
        y: Math.round(pt.y - (heightOf(n) + 18) / 2),
      }
    }
  }
  return resolveOverlaps(out, list, heightOf, 30)
}

export function buildFlowEdges(
  allNodes: LineageNode[],
  allEdges: LineageEdge[],
  visibleIds: Set<string>,
  opts: {
    focus: string | null
    trace: { up: Set<string>; down: Set<string> }
    layoutPreset: LayoutPreset
    edgeStyle: EdgeStyle
  },
): Edge[] {
  const { focus, trace, layoutPreset, edgeStyle } = opts
  return allEdges
    .filter((e) => visibleIds.has(e.from) && visibleIds.has(e.to))
    .map((e, idx) => {
      const isInputFlow = focus !== null && (e.to === focus || (trace.up.has(e.to) && trace.up.has(e.from)))
      const isOutputFlow = focus !== null && (e.from === focus || (trace.down.has(e.from) && trace.down.has(e.to)))
      const isActive = isInputFlow || isOutputFlow
      const isDimmed = focus !== null && !isActive

      const fromLayer = allNodes.find((n) => n.id === e.from)?.layer
      const strokeColor = isInputFlow
        ? '#059669'
        : isOutputFlow
          ? '#d97706'
          : fromLayer === 'dimension'
            ? '#16a34a'
            : '#64748b'

      const rawLabel = e.keys && e.keys.length > 0 ? e.keys.join(' | ') : ''
      const shortLabel = rawLabel.length > 34 ? `${rawLabel.slice(0, 33)}…` : rawLabel
      const showLabel = Boolean(shortLabel) && (layoutPreset === 'star' || isActive)

      return {
        id: `${e.from}->${e.to}-${idx}`,
        source: e.from,
        target: e.to,
        type: edgeStyle,
        animated: isActive || layoutPreset === 'star',
        label: showLabel ? shortLabel : undefined,
        labelStyle: { fontSize: '10.5px', fontWeight: 700, fill: 'var(--text)' },
        labelBgStyle: { fill: 'var(--surface)', fillOpacity: 0.95, stroke: strokeColor, strokeWidth: 1 },
        labelBgPadding: [6, 3],
        labelBgBorderRadius: 6,
        markerEnd: { type: MarkerType.ArrowClosed, width: 18, height: 18, color: strokeColor },
        style: {
          stroke: strokeColor,
          strokeWidth: isActive ? 2.8 : 1.6,
          opacity: isDimmed ? 0.08 : 0.88,
        },
      }
    })
}

export function buildMermaidDiagram(graph: LineageGraph, mode: 'canvas' | 'matrix' | 'kanban'): string {
  if (mode === 'canvas' || mode === 'matrix') {
    const lines = ['erDiagram']
    const marts = graph.nodes.filter((n) => n.layer === 'dimension' || n.layer === 'fact')
    const martIds = new Set(marts.map((m) => m.id))
    for (const m of marts) {
      lines.push(`    ${m.name} {`)
      for (const col of m.columns.slice(0, 12)) {
        const role = col.endsWith('_sk') ? 'PK' : col.endsWith('_id') ? 'FK' : ''
        lines.push(`        string ${col}${role ? ` ${role}` : ''}`)
      }
      lines.push('    }')
    }
    for (const e of graph.edges) {
      if (!martIds.has(e.from) || !martIds.has(e.to)) continue
      const a = graph.nodes.find((n) => n.id === e.from)?.name
      const b = graph.nodes.find((n) => n.id === e.to)?.name
      if (a && b) {
        const lbl = e.keys && e.keys.length > 0 ? e.keys[0] : 'rel'
        lines.push(`    ${a} ||--o{ ${b} : "${lbl}"`)
      }
    }
    return lines.join('\n')
  }
  const lines = ['flowchart LR']
  const safeId = (id: string) => id.replace(/[^a-zA-Z0-9_]/g, '_')
  for (const n of graph.nodes) lines.push(`    ${safeId(n.id)}["${n.label}"]`)
  for (const e of graph.edges) lines.push(`    ${safeId(e.from)} --> ${safeId(e.to)}`)
  return lines.join('\n')
}
