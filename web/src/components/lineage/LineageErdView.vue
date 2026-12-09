<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { LineageEdge, LineageNode } from '@/api/v2'

const props = defineProps<{
  nodes: LineageNode[]
  edges: LineageEdge[]
  selectedId: string | null
}>()

const emit = defineEmits<{
  select: [id: string]
}>()

const erdSubMode = ref<'star' | 'all_marts'>('star')
const focusFactId = ref('')
const showAllCols = ref(true)
const zoom = ref(1)

const factNodes = computed(() => props.nodes.filter((n) => n.layer === 'fact').sort((a, b) => a.label.localeCompare(b.label)))
const dimNodes = computed(() => props.nodes.filter((n) => n.layer === 'dimension').sort((a, b) => a.label.localeCompare(b.label)))

watch(
  factNodes,
  (list) => {
    if (list.length > 0 && !list.some((f) => f.id === focusFactId.value)) {
      focusFactId.value = list[0]?.id || ''
    }
  },
  { immediate: true },
)

interface ColBadge {
  name: string
  tag: 'SK' | 'PK' | 'FK' | 'DATE' | 'NUM' | 'COL'
}

function classifyColumns(node: LineageNode): ColBadge[] {
  const out = node.columns.map((c, idx) => {
    const low = c.toLowerCase()
    let tag: ColBadge['tag'] = 'COL'
    if (low.endsWith('_sk')) tag = 'SK'
    else if (idx === 0 || (node.layer === 'dimension' && idx === 1)) tag = 'PK'
    else if (low.endsWith('_id') || low.endsWith('_code') || low.endsWith('_pk')) tag = 'FK'
    else if (low.endsWith('_date') || low.endsWith('_at') || low.endsWith('_ts')) tag = 'DATE'
    else if (/(amount|price|qty|quantity|total|cost|fee|discount|revenue|count|duration|balance|limit|hours|weight|rate)/i.test(low)) {
      tag = 'NUM'
    }
    return { name: c, tag }
  })
  if (showAllCols.value) return out.slice(0, 12)
  return out.filter((c) => c.tag === 'SK' || c.tag === 'PK' || c.tag === 'FK' || c.tag === 'DATE').slice(0, 8)
}

function cardHeight(node: LineageNode): number {
  const cols = classifyColumns(node)
  return 38 + Math.max(1, cols.length) * 21 + 10
}

const CARD_W = 246

const layout = computed(() => {
  type Box = { node: LineageNode; x: number; y: number; h: number; cols: ColBadge[]; accent: string }
  const boxes: Box[] = []
  const byId = new Map<string, Box>()

  const accentOf = (layer: LineageNode['layer']) =>
    layer === 'fact' ? '#d97706' : layer === 'dimension' ? '#16a34a' : '#2563eb'

  if (erdSubMode.value === 'star' && focusFactId.value) {
    const fact = factNodes.value.find((f) => f.id === focusFactId.value)
    if (fact) {
      const upstreamIds = new Set(props.edges.filter((e) => e.to === fact.id).map((e) => e.from))
      const linkedDims = dimNodes.value.filter((d) => upstreamIds.has(d.id))
      const linkedStgs = props.nodes.filter((n) => n.layer === 'staging' && upstreamIds.has(n.id))
      const leftList = linkedStgs
      const rightList = linkedDims

      const leftX = 28
      const centerX = leftList.length > 0 ? 350 : 40
      const rightX = centerX + CARD_W + 115

      let ly = 36
      for (const s of leftList) {
        const h = cardHeight(s)
        const box: Box = { node: s, x: leftX, y: ly, h, cols: classifyColumns(s), accent: accentOf(s.layer) }
        boxes.push(box)
        byId.set(s.id, box)
        ly += h + 20
      }

      let ry = 36
      for (const d of rightList) {
        const h = cardHeight(d)
        const box: Box = { node: d, x: rightX, y: ry, h, cols: classifyColumns(d), accent: accentOf(d.layer) }
        boxes.push(box)
        byId.set(d.id, box)
        ry += h + 20
      }

      const fh = cardHeight(fact)
      const maxSideH = Math.max(ly, ry, fh + 72)
      const fy = Math.max(36, Math.round((maxSideH - fh) / 2))
      const fbox: Box = { node: fact, x: centerX, y: fy, h: fh, cols: classifyColumns(fact), accent: accentOf('fact') }
      boxes.push(fbox)
      byId.set(fact.id, fbox)
    }
  } else {
    // Full Marts ERD: Dimensions on left, Facts on right
    let dy = 32
    for (const d of dimNodes.value) {
      const h = cardHeight(d)
      const box: Box = { node: d, x: 32, y: dy, h, cols: classifyColumns(d), accent: accentOf('dimension') }
      boxes.push(box)
      byId.set(d.id, box)
      dy += h + 22
    }
    let fy = 32
    for (const f of factNodes.value) {
      const h = cardHeight(f)
      const box: Box = { node: f, x: 32 + CARD_W + 170, y: fy, h, cols: classifyColumns(f), accent: accentOf('fact') }
      boxes.push(box)
      byId.set(f.id, box)
      fy += h + 22
    }
  }

  const maxX = boxes.reduce((acc, b) => Math.max(acc, b.x + CARD_W + 40), 760)
  const maxY = boxes.reduce((acc, b) => Math.max(acc, b.y + b.h + 40), 340)

  const links = props.edges
    .map((e, idx) => {
      const a = byId.get(e.from)
      const b = byId.get(e.to)
      if (!a || !b) return null
      const aIsLeft = a.x <= b.x
      const x1 = aIsLeft ? a.x + CARD_W : a.x
      const y1 = a.y + 32 + (idx % 3) * 8
      const x2 = aIsLeft ? b.x : b.x + CARD_W
      const y2 = b.y + 32 + (idx % 3) * 8
      const dx = Math.max(46, Math.abs(x2 - x1) * 0.45) * (aIsLeft ? 1 : -1)
      const d = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`
      const mx = (x1 + x2) / 2
      const my = (y1 + y2) / 2
      const keyLabel = (e.keys && e.keys.length > 0 ? e.keys[0] : '') || ''
      const active = props.selectedId !== null && (props.selectedId === e.from || props.selectedId === e.to)
      const dimmed = props.selectedId !== null && !active
      return {
        id: `${e.from}-${e.to}-${idx}`,
        d,
        mx,
        my,
        keyLabel: keyLabel.length > 26 ? `${keyLabel.slice(0, 25)}…` : keyLabel,
        fullTitle: e.keys && e.keys.length > 0 ? `${a.node.label} (1) ──< (N) ${b.node.label}: ${e.keys.join(' | ')}` : `${a.node.label} → ${b.node.label}`,
        active,
        dimmed,
        isDimToFact: a.node.layer === 'dimension' && b.node.layer === 'fact',
      }
    })
    .filter((x): x is NonNullable<typeof x> => x !== null)

  return { width: maxX, height: maxY, boxes, links }
})

function trimText(s: string, max = 22): string {
  return s.length > max ? `${s.slice(0, max - 1)}…` : s
}

function stepZoom(delta: number) {
  zoom.value = Math.min(1.4, Math.max(0.6, Number((zoom.value + delta).toFixed(2))))
}
</script>

<template>
  <div class="erd-shell card">
    <div class="erd-toolbar">
      <div class="erd-controls">
        <div class="seg-group" role="group" aria-label="Kiểu lược đồ ERD">
          <button
            type="button"
            class="seg-btn"
            :class="{ active: erdSubMode === 'star' }"
            @click="erdSubMode = 'star'"
          >
            ⭐ Star Schema (1 Fact trung tâm)
          </button>
          <button
            type="button"
            class="seg-btn"
            :class="{ active: erdSubMode === 'all_marts' }"
            @click="erdSubMode = 'all_marts'"
          >
            🗂 Toàn bộ ERD (Dim ↔ Fact)
          </button>
        </div>

        <select
          v-if="erdSubMode === 'star' && factNodes.length > 0"
          id="erd-fact-select"
          v-model="focusFactId"
          aria-label="Chọn bảng Fact trung tâm"
          class="fact-select"
        >
          <option v-for="f in factNodes" :key="f.id" :value="f.id">{{ f.label }}</option>
        </select>

        <label class="col-toggle">
          <input v-model="showAllCols" type="checkbox" />
          <span>Hiện đủ cột</span>
        </label>
      </div>

      <div class="zoom-controls">
        <button type="button" class="btn btn-sm" aria-label="Thu nhỏ" @click="stepZoom(-0.15)">−</button>
        <span class="zoom-val">{{ Math.round(zoom * 100) }}%</span>
        <button type="button" class="btn btn-sm" aria-label="Phóng to" @click="stepZoom(0.15)">+</button>
        <button type="button" class="btn btn-sm" @click="zoom = 1">100%</button>
      </div>
    </div>

    <div v-if="factNodes.length === 0 && dimNodes.length === 0" class="muted" style="padding: 14px">
      Chưa có bảng Dimension hoặc Fact để vẽ lược đồ ERD / Star Schema.
    </div>

    <div v-else class="svg-viewport">
      <svg
        :width="layout.width * zoom"
        :height="layout.height * zoom"
        :viewBox="`0 0 ${layout.width} ${layout.height}`"
        role="img"
        aria-label="Lược đồ ERD và Star Schema"
      >
        <defs>
          <marker id="erd-many" viewBox="0 0 12 12" refX="11" refY="6" markerWidth="9" markerHeight="9" orient="auto">
            <path d="M 0 6 L 11 1 M 0 6 L 11 6 M 0 6 L 11 11" fill="none" stroke="currentColor" stroke-width="1.5" class="crow-stroke" />
          </marker>
          <marker id="erd-one" viewBox="0 0 8 12" refX="2" refY="6" markerWidth="7" markerHeight="9" orient="auto">
            <path d="M 4 1 L 4 11" fill="none" stroke="currentColor" stroke-width="1.8" class="crow-stroke" />
          </marker>
        </defs>

        <!-- Relationship Lines -->
        <g v-for="lk in layout.links" :key="lk.id">
          <path
            :d="lk.d"
            fill="none"
            class="erd-link"
            :class="{ active: lk.active, dimmed: lk.dimmed, dimfact: lk.isDimToFact }"
            marker-start="url(#erd-one)"
            marker-end="url(#erd-many)"
          >
            <title>{{ lk.fullTitle }}</title>
          </path>
          <g v-if="lk.keyLabel && erdSubMode === 'star'" :transform="`translate(${lk.mx}, ${lk.my})`">
            <rect x="-78" y="-10" width="156" height="20" rx="10" class="key-pill-bg" />
            <text text-anchor="middle" y="4" class="key-pill-txt">{{ lk.keyLabel }}</text>
          </g>
        </g>

        <!-- ERD Table Cards -->
        <g
          v-for="b in layout.boxes"
          :key="b.node.id"
          class="erd-card"
          :class="{ selected: selectedId === b.node.id }"
          :transform="`translate(${b.x}, ${b.y})`"
          @click="emit('select', b.node.id)"
        >
          <rect :width="CARD_W" :height="b.h" rx="8" class="card-bg" />
          <path :d="`M 0 8 Q 0 0 8 0 L ${CARD_W - 8} 0 Q ${CARD_W} 0 ${CARD_W} 8 L ${CARD_W} 32 L 0 32 Z`" :fill="b.accent" />
          <text x="10" y="21" class="card-head-txt">{{ trimText(b.node.label, 27) }}</text>

          <g v-for="(c, ci) in b.cols" :key="c.name" :transform="`translate(0, ${38 + ci * 21})`">
            <rect x="8" y="2" width="32" height="16" rx="4" :class="`tag-bg tag-${c.tag.toLowerCase()}`" />
            <text x="24" y="13" text-anchor="middle" :class="`tag-txt tag-${c.tag.toLowerCase()}`">{{ c.tag }}</text>
            <text x="48" y="14" class="col-txt">{{ trimText(c.name, 24) }}</text>
          </g>
          <text v-if="b.node.columns.length > b.cols.length" x="10" :y="b.h - 4" class="more-txt">
            + {{ b.node.columns.length - b.cols.length }} cột khác...
          </text>
        </g>
      </svg>
    </div>
  </div>
</template>

<style scoped>
.erd-shell {
  padding: 14px;
}
.erd-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.erd-controls {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.seg-group {
  display: inline-flex;
  padding: 3px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--surface-2);
  gap: 4px;
}
.seg-btn {
  border: none;
  background: transparent;
  color: var(--text-muted);
  padding: 5px 10px;
  border-radius: 5px;
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}
.seg-btn.active {
  background: var(--surface);
  color: var(--accent);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.08);
}
.fact-select {
  padding: 5px 10px;
  font-size: 13px;
  min-width: 220px;
}
.col-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  cursor: pointer;
}
.zoom-controls {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.zoom-val {
  min-width: 42px;
  text-align: center;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-muted);
}
.svg-viewport {
  overflow: auto;
  max-height: 640px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--bg);
}
.erd-link {
  stroke: var(--text-muted);
  stroke-width: 1.6;
  stroke-opacity: 0.55;
  color: var(--text-muted);
}
.erd-link.dimfact {
  stroke: #16a34a;
  color: #16a34a;
}
.erd-link.active {
  stroke: var(--accent);
  color: var(--accent);
  stroke-width: 2.6;
  stroke-opacity: 1;
}
.erd-link.dimmed {
  stroke-opacity: 0.12;
}
.crow-stroke {
  stroke: var(--text-muted);
}
.key-pill-bg {
  fill: var(--surface);
  stroke: var(--border);
  stroke-width: 1;
}
.key-pill-txt {
  fill: var(--text);
  font-size: 10px;
  font-family: ui-monospace, monospace;
}
.erd-card {
  cursor: pointer;
}
.card-bg {
  fill: var(--surface);
  stroke: var(--border);
  stroke-width: 1.4;
}
.erd-card:hover .card-bg,
.erd-card.selected .card-bg {
  stroke: var(--accent);
  stroke-width: 2.2;
}
.card-head-txt {
  fill: #ffffff;
  font-size: 12.5px;
  font-weight: 700;
}
.col-txt {
  fill: var(--text);
  font-size: 11.5px;
  font-family: ui-monospace, monospace;
}
.more-txt {
  fill: var(--text-muted);
  font-size: 10px;
}
.tag-bg {
  fill: var(--surface-2);
}
.tag-txt {
  font-size: 9px;
  font-weight: 700;
  fill: var(--text-muted);
}
.tag-bg.tag-sk {
  fill: var(--accent-soft);
}
.tag-txt.tag-sk {
  fill: var(--accent);
}
.tag-bg.tag-pk {
  fill: var(--success-soft);
}
.tag-txt.tag-pk {
  fill: var(--success);
}
.tag-bg.tag-fk {
  fill: rgba(37, 99, 235, 0.14);
}
.tag-txt.tag-fk {
  fill: #2563eb;
}
.tag-bg.tag-num {
  fill: var(--warning-soft);
}
.tag-txt.tag-num {
  fill: var(--warning);
}
</style>
