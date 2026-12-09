<script setup lang="ts">
import { computed, ref } from 'vue'
import type { LineageEdge, LineageNode } from '@/api/v2'

const props = defineProps<{
  nodes: LineageNode[]
  edges: LineageEdge[]
  selectedId: string | null
  relatedIds: Set<string>
  searchQuery: string
}>()

const emit = defineEmits<{
  select: [id: string]
}>()

const zoom = ref(1)
const visibleLayers = ref<Record<LineageNode['layer'], boolean>>({
  source: true,
  staging: true,
  dimension: true,
  fact: true,
})

const layerMeta: Array<{ key: LineageNode['layer']; title: string; color: string }> = [
  { key: 'source', title: '1. Nguồn DB', color: '#64748b' },
  { key: 'staging', title: '2. Staging', color: '#2563eb' },
  { key: 'dimension', title: '3. Dimension', color: '#16a34a' },
  { key: 'fact', title: '4. Fact', color: '#d97706' },
]

const NODE_W = 215
const NODE_H = 54
const GAP_X = 95
const GAP_Y = 16
const PAD_X = 28
const PAD_TOP = 54

const activeLayers = computed(() => layerMeta.filter((l) => visibleLayers.value[l.key]))

const filteredNodes = computed(() => {
  const q = props.searchQuery.trim().toLowerCase()
  return props.nodes.filter((n) => {
    if (!visibleLayers.value[n.layer]) return false
    if (!q) return true
    return n.label.toLowerCase().includes(q) || n.columns.some((c) => c.toLowerCase().includes(q))
  })
})

const layout = computed(() => {
  const cols = activeLayers.value
  const pos = new Map<string, { x: number; y: number; node: LineageNode; color: string }>()
  let maxRows = 1

  cols.forEach((col, ci) => {
    const list = filteredNodes.value
      .filter((n) => n.layer === col.key)
      .sort((a, b) => a.label.localeCompare(b.label))
    maxRows = Math.max(maxRows, list.length)
    const x = PAD_X + ci * (NODE_W + GAP_X)
    list.forEach((node, ri) => {
      const y = PAD_TOP + ri * (NODE_H + GAP_Y)
      pos.set(node.id, { x, y, node, color: col.color })
    })
  })

  const width = Math.max(680, PAD_X * 2 + cols.length * NODE_W + Math.max(0, cols.length - 1) * GAP_X)
  const height = Math.max(280, PAD_TOP + maxRows * (NODE_H + GAP_Y) + 28)

  const paths = props.edges
    .map((e, idx) => {
      const a = pos.get(e.from)
      const b = pos.get(e.to)
      if (!a || !b) return null
      const x1 = a.x + NODE_W
      const y1 = a.y + NODE_H / 2
      const x2 = b.x
      const y2 = b.y + NODE_H / 2
      const dx = Math.max(42, Math.abs(x2 - x1) * 0.48)
      const d = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`
      const isRelated =
        props.selectedId !== null && props.relatedIds.has(e.from) && props.relatedIds.has(e.to)
      const isDimmed = props.selectedId !== null && !isRelated
      return {
        id: `${e.from}->${e.to}-${idx}`,
        d,
        isRelated,
        isDimmed,
        title: e.keys && e.keys.length > 0 ? `${a.node.label} → ${b.node.label} (${e.keys.join('; ')})` : `${a.node.label} → ${b.node.label}`,
      }
    })
    .filter((x): x is NonNullable<typeof x> => x !== null)

  return {
    width,
    height,
    columns: cols.map((col, ci) => ({
      ...col,
      x: PAD_X + ci * (NODE_W + GAP_X),
      count: filteredNodes.value.filter((n) => n.layer === col.key).length,
    })),
    items: Array.from(pos.values()),
    paths,
  }
})

function trimLabel(s: string): string {
  return s.length > 26 ? `${s.slice(0, 25)}…` : s
}

function stepZoom(delta: number) {
  zoom.value = Math.min(1.5, Math.max(0.55, Number((zoom.value + delta).toFixed(2))))
}
</script>

<template>
  <div class="dag-shell card">
    <div class="dag-toolbar">
      <div class="layer-toggles">
        <label v-for="l in layerMeta" :key="l.key" class="layer-pill">
          <input v-model="visibleLayers[l.key]" type="checkbox" />
          <span class="dot" :style="{ background: l.color }" />
          <span>{{ l.title }}</span>
        </label>
      </div>
      <div class="zoom-controls">
        <button type="button" class="btn btn-sm" aria-label="Thu nhỏ" @click="stepZoom(-0.15)">−</button>
        <span class="zoom-val">{{ Math.round(zoom * 100) }}%</span>
        <button type="button" class="btn btn-sm" aria-label="Phóng to" @click="stepZoom(0.15)">+</button>
        <button type="button" class="btn btn-sm" @click="zoom = 1">100%</button>
      </div>
    </div>

    <div class="svg-viewport">
      <svg
        :width="layout.width * zoom"
        :height="layout.height * zoom"
        :viewBox="`0 0 ${layout.width} ${layout.height}`"
        role="img"
        aria-label="Sơ đồ DAG luồng dữ liệu"
      >
        <defs>
          <marker id="dag-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto">
            <path d="M 0 1 L 10 5 L 0 9 z" class="arrow-head" />
          </marker>
          <marker id="dag-arrow-hi" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
            <path d="M 0 1 L 10 5 L 0 9 z" class="arrow-head-hi" />
          </marker>
        </defs>

        <!-- Layer Column Headers -->
        <g v-for="col in layout.columns" :key="col.key">
          <rect :x="col.x" y="10" :width="NODE_W" height="30" rx="6" class="col-header-bg" />
          <circle :cx="col.x + 14" cy="25" r="4.5" :fill="col.color" />
          <text :x="col.x + 25" y="29" class="col-header-text">{{ col.title }} ({{ col.count }})</text>
        </g>

        <!-- Curved Edges -->
        <g>
          <path
            v-for="p in layout.paths"
            :key="p.id"
            :d="p.d"
            fill="none"
            class="dag-edge"
            :class="{ related: p.isRelated, dimmed: p.isDimmed }"
            :marker-end="p.isRelated ? 'url(#dag-arrow-hi)' : 'url(#dag-arrow)'"
          >
            <title>{{ p.title }}</title>
          </path>
        </g>

        <!-- Nodes -->
        <g
          v-for="item in layout.items"
          :key="item.node.id"
          class="dag-node"
          :class="{
            selected: selectedId === item.node.id,
            highlighted: selectedId !== null && relatedIds.has(item.node.id),
            dimmed: selectedId !== null && !relatedIds.has(item.node.id),
          }"
          :transform="`translate(${item.x}, ${item.y})`"
          @click="emit('select', item.node.id)"
        >
          <title>{{ item.node.label }} ({{ item.node.columns.length }} cột)</title>
          <rect width="215" height="54" rx="8" class="node-bg" />
          <rect width="5" height="54" rx="2" :fill="item.color" />
          <text x="14" y="23" class="node-title">{{ trimLabel(item.node.label) }}</text>
          <text x="14" y="42" class="node-sub">
            {{ item.node.columns.length > 0 ? `${item.node.columns.length} cột` : 'Bảng nguồn DB' }}
          </text>
        </g>
      </svg>
    </div>
  </div>
</template>

<style scoped>
.dag-shell {
  padding: 14px;
}
.dag-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.layer-toggles {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.layer-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  font-size: 12.5px;
  cursor: pointer;
}
.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.zoom-controls {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.zoom-val {
  min-width: 44px;
  text-align: center;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-muted);
}
.svg-viewport {
  overflow: auto;
  max-height: 620px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--bg);
}
.col-header-bg {
  fill: var(--surface-2);
  stroke: var(--border);
  stroke-width: 1;
}
.col-header-text {
  fill: var(--text);
  font-size: 12px;
  font-weight: 700;
}
.dag-edge {
  stroke: var(--text-muted);
  stroke-width: 1.4;
  stroke-opacity: 0.42;
  transition: stroke 0.15s ease, stroke-opacity 0.15s ease, stroke-width 0.15s ease;
}
.dag-edge.related {
  stroke: var(--accent);
  stroke-width: 2.6;
  stroke-opacity: 1;
}
.dag-edge.dimmed {
  stroke-opacity: 0.08;
}
.arrow-head {
  fill: var(--text-muted);
  fill-opacity: 0.55;
}
.arrow-head-hi {
  fill: var(--accent);
}
.dag-node {
  cursor: pointer;
  transition: opacity 0.15s ease;
}
.dag-node.dimmed {
  opacity: 0.25;
}
.node-bg {
  fill: var(--surface);
  stroke: var(--border);
  stroke-width: 1.2;
}
.dag-node:hover .node-bg,
.dag-node.highlighted .node-bg {
  stroke: var(--accent);
  stroke-width: 1.8;
}
.dag-node.selected .node-bg {
  fill: var(--accent-soft);
  stroke: var(--accent);
  stroke-width: 2.2;
}
.node-title {
  fill: var(--text);
  font-size: 12.5px;
  font-weight: 700;
}
.node-sub {
  fill: var(--text-muted);
  font-size: 11px;
}
</style>
