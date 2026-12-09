<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  Background,
  Controls,
  MarkerType,
  MiniMap,
  Panel,
  Position,
  VueFlow,
  setupVueFlow,
  type ColorMode,
  type Edge,
  type Node,
  type NodeDragEvent,
  type NodeMouseEvent,
} from '@xyflow/vue'
import '@xyflow/vue/style.css'
import type { LineageEdge, LineageNode } from '@/api/v2'
import TableNodeCard, { type TableFlowNode, type TableNodeData } from '@/components/lineage/TableNodeCard.vue'

type LayoutPreset = 'dag' | 'star' | 'erd' | 'grid'
type EdgeStyle = 'default' | 'smoothstep' | 'straight'

const props = defineProps<{
  nodes: LineageNode[]
  edges: LineageEdge[]
  selectedId: string | null
  relatedIds: Set<string>
}>()

const emit = defineEmits<{
  select: [id: string | null]
}>()

const { fitView } = setupVueFlow()

const layoutPreset = ref<LayoutPreset>('erd')
const edgeStyle = ref<EdgeStyle>('smoothstep')
const focusFactId = ref('')
const isolateSelected = ref(false)
const snapToGrid = ref(true)
const expandAllCols = ref(true)
const searchQuery = ref('')
const expandedMap = ref<Record<string, boolean>>({})
const savedPositions = ref<Record<string, { x: number; y: number }>>({})
const colorMode = ref<ColorMode>('light')

const visibleLayers = ref<Record<LineageNode['layer'], boolean>>({
  source: false,
  staging: true,
  dimension: true,
  fact: true,
})

const layerDefs: Array<{ key: LineageNode['layer']; label: string; color: string }> = [
  { key: 'source', label: 'Nguồn DB', color: '#64748b' },
  { key: 'staging', label: 'Staging', color: '#2563eb' },
  { key: 'dimension', label: 'Dimension', color: '#16a34a' },
  { key: 'fact', label: 'Fact', color: '#d97706' },
]

const factNodes = computed(() =>
  props.nodes.filter((n) => n.layer === 'fact').sort((a, b) => a.label.localeCompare(b.label)),
)

watch(
  factNodes,
  (list) => {
    if (list.length > 0 && !list.some((f) => f.id === focusFactId.value)) {
      focusFactId.value = list[0]?.id || ''
    }
  },
  { immediate: true },
)

function storageKey(): string {
  return `dimfact_v2_canvas_pos_${layoutPreset.value}_${layoutPreset.value === 'star' ? focusFactId.value : 'all'}`
}

function loadSavedPositions() {
  try {
    const raw = localStorage.getItem(storageKey())
    savedPositions.value = raw ? (JSON.parse(raw) as Record<string, { x: number; y: number }>) : {}
  } catch {
    savedPositions.value = {}
  }
}

function persistPositions() {
  try {
    localStorage.setItem(storageKey(), JSON.stringify(savedPositions.value))
  } catch {
    // Ignore storage quota issues.
  }
}

function switchPreset(preset: LayoutPreset) {
  layoutPreset.value = preset
  if (preset === 'dag') {
    visibleLayers.value = { source: true, staging: true, dimension: true, fact: true }
    expandAllCols.value = false
  } else if (preset === 'erd') {
    visibleLayers.value = { source: false, staging: false, dimension: true, fact: true }
    expandAllCols.value = true
  } else if (preset === 'star') {
    visibleLayers.value = { source: false, staging: true, dimension: true, fact: true }
    expandAllCols.value = true
  } else {
    visibleLayers.value = { source: false, staging: true, dimension: true, fact: true }
    expandAllCols.value = true
  }
  expandedMap.value = {}
  loadSavedPositions()
  rebuildGraph(true)
}

function resetPositions() {
  savedPositions.value = {}
  localStorage.removeItem(storageKey())
  rebuildGraph(true)
}

function toggleNodeExpand(id: string) {
  const cur = expandedMap.value[id] ?? expandAllCols.value
  expandedMap.value = { ...expandedMap.value, [id]: !cur }
}

function focusSingleNode(id: string) {
  emit('select', id)
  fitView({ nodes: [{ id }], duration: 280, padding: 0.45 })
}

function jumpSearch() {
  const q = searchQuery.value.trim().toLowerCase()
  if (!q) return
  const found = flowNodes.value.find(
    (n) =>
      n.data.lineage.label.toLowerCase().includes(q) ||
      n.data.lineage.columns.some((c) => c.toLowerCase().includes(q)),
  )
  if (found) focusSingleNode(found.id)
}

function activeColsFor(nodeId: string): string[] {
  if (!props.selectedId) return []
  const cols: string[] = []
  for (const e of props.edges) {
    if (e.from !== nodeId && e.to !== nodeId) continue
    if (!props.relatedIds.has(e.from) || !props.relatedIds.has(e.to)) continue
    for (const k of e.keys || []) {
      for (const part of k.split('&')) {
        const eq = part.split('=')
        for (const side of eq) {
          const clean = side.trim().replace(/^['"]|['"]$/g, '')
          if (clean) cols.push(clean)
        }
      }
    }
  }
  return cols
}

function computeVisibleLineageNodes(): LineageNode[] {
  let list = props.nodes.filter((n) => visibleLayers.value[n.layer])

  if (layoutPreset.value === 'star' && focusFactId.value) {
    const allowed = new Set<string>([focusFactId.value])
    for (const e of props.edges) {
      if (e.to === focusFactId.value) allowed.add(e.from)
    }
    list = list.filter((n) => allowed.has(n.id))
  }

  if (isolateSelected.value && props.selectedId) {
    list = list.filter((n) => props.relatedIds.has(n.id))
  }

  return list
}

function computeAutoPositions(list: LineageNode[]): Record<string, { x: number; y: number }> {
  const out: Record<string, { x: number; y: number }> = {}
  const colW = 340
  const estHeight = (n: LineageNode) => {
    const exp = expandedMap.value[n.id] ?? expandAllCols.value
    if (!exp || n.columns.length === 0) return 96
    return Math.min(290, 56 + n.columns.length * 24)
  }

  if (layoutPreset.value === 'star' && focusFactId.value) {
    const fact = list.find((n) => n.id === focusFactId.value)
    const stgs = list.filter((n) => n.layer === 'staging').sort((a, b) => a.label.localeCompare(b.label))
    const dims = list.filter((n) => n.layer === 'dimension').sort((a, b) => a.label.localeCompare(b.label))
    const centerX = stgs.length > 0 ? 400 : 80
    const centerY = 240
    if (fact) out[fact.id] = { x: centerX, y: centerY }

    // Staging inputs stacked cleanly on the left
    stgs.forEach((s, i) => {
      const offset = (i - (stgs.length - 1) / 2) * 240
      out[s.id] = { x: 20, y: centerY + offset }
    })

    // Dimensions orbiting cleanly in an arc on the right/around Fact
    dims.forEach((d, i) => {
      const count = dims.length
      if (count <= 4) {
        const offset = (i - (count - 1) / 2) * 255
        out[d.id] = { x: centerX + 410, y: centerY + offset }
      } else {
        const angle = -Math.PI / 2 + (i * 2 * Math.PI) / count
        out[d.id] = {
          x: Math.round(centerX + Math.cos(angle) * 430),
          y: Math.round(centerY + Math.sin(angle) * 320),
        }
      }
    })
    return out
  }

  if (layoutPreset.value === 'grid') {
    const cols = 4
    list
      .slice()
      .sort((a, b) => a.layer.localeCompare(b.layer) || a.label.localeCompare(b.label))
      .forEach((n, i) => {
        const c = i % cols
        const r = Math.floor(i / cols)
        out[n.id] = { x: 30 + c * 310, y: 30 + r * 290 }
      })
    return out
  }

  // DAG or ERD layered left-to-right
  const order: LineageNode['layer'][] = ['source', 'staging', 'dimension', 'fact']
  const presentLayers = order.filter((l) => list.some((n) => n.layer === l))
  presentLayers.forEach((layer, ci) => {
    const items = list.filter((n) => n.layer === layer).sort((a, b) => a.label.localeCompare(b.label))
    let y = 30
    items.forEach((n) => {
      out[n.id] = { x: 30 + ci * colW, y }
      y += estHeight(n) + 26
    })
  })
  return out
}

const flowNodes = ref<TableFlowNode[]>([])
const flowEdges = ref<Edge[]>([])

function rebuildGraph(runFit = false) {
  const list = computeVisibleLineageNodes()
  const autoPos = computeAutoPositions(list)
  const visibleIds = new Set(list.map((n) => n.id))
  const q = searchQuery.value.trim().toLowerCase()

  flowNodes.value = list.map((n) => {
    const isExpanded = expandedMap.value[n.id] ?? expandAllCols.value
    const matchesSearch =
      !q || n.label.toLowerCase().includes(q) || n.columns.some((c) => c.toLowerCase().includes(q))
    const isSelected = props.selectedId === n.id
    const isHighlighted = props.selectedId !== null && props.relatedIds.has(n.id)
    const isDimmed = (props.selectedId !== null && !isHighlighted) || (Boolean(q) && !matchesSearch)
    return {
      id: n.id,
      type: 'dbtable',
      position: savedPositions.value[n.id] || autoPos[n.id] || { x: 40, y: 40 },
      sourcePosition: Position.Right,
      targetPosition: Position.Left,
      data: {
        lineage: n,
        expanded: isExpanded,
        isSelected,
        isHighlighted,
        isDimmed,
        activeCols: activeColsFor(n.id),
        onToggleExpand: toggleNodeExpand,
        onFocusNode: focusSingleNode,
      },
    }
  })

  flowEdges.value = props.edges
    .filter((e) => visibleIds.has(e.from) && visibleIds.has(e.to))
    .map((e, idx) => {
      const isRelated =
        props.selectedId !== null && props.relatedIds.has(e.from) && props.relatedIds.has(e.to)
      const isDimmed = props.selectedId !== null && !isRelated
      const fromLayer = props.nodes.find((n) => n.id === e.from)?.layer
      const isDimLink = fromLayer === 'dimension'
      const strokeColor = isRelated ? '#2563eb' : isDimLink ? '#16a34a' : '#64748b'
      const rawLabel = e.keys && e.keys.length > 0 ? e.keys.join(' | ') : ''
      const shortLabel = rawLabel.length > 34 ? `${rawLabel.slice(0, 33)}…` : rawLabel
      const showLabel = Boolean(shortLabel) && (layoutPreset.value === 'star' || isRelated)

      return {
        id: `${e.from}->${e.to}-${idx}`,
        source: e.from,
        target: e.to,
        type: edgeStyle.value,
        animated: isRelated || layoutPreset.value === 'star',
        label: showLabel ? shortLabel : undefined,
        labelStyle: { fontSize: '10.5px', fontWeight: 600, fill: 'var(--text)' },
        labelBgStyle: { fill: 'var(--surface)', fillOpacity: 0.92, stroke: 'var(--border)', strokeWidth: 1 },
        labelBgPadding: [6, 3],
        labelBgBorderRadius: 6,
        markerEnd: {
          type: MarkerType.ArrowClosed,
          width: 16,
          height: 16,
          color: strokeColor,
        },
        style: {
          stroke: strokeColor,
          strokeWidth: isRelated ? 2.6 : 1.7,
          opacity: isDimmed ? 0.12 : 0.85,
        },
      }
    })

  if (runFit) {
    nextTick(() => {
      setTimeout(() => {
        fitView({ duration: 280, padding: 0.16 })
      }, 30)
    })
  }
}

function onNodeClick({ node }: NodeMouseEvent) {
  emit('select', props.selectedId === node.id ? null : node.id)
}

function onNodeDragStop({ node }: NodeDragEvent) {
  savedPositions.value = {
    ...savedPositions.value,
    [node.id]: { x: Math.round(node.position.x), y: Math.round(node.position.y) },
  }
  persistPositions()
}

function onPaneClick() {
  emit('select', null)
}

function miniMapColor(node: Node): string {
  const layer = (node.data as unknown as TableNodeData | undefined)?.lineage?.layer
  if (layer === 'fact') return '#d97706'
  if (layer === 'dimension') return '#16a34a'
  if (layer === 'staging') return '#2563eb'
  return '#64748b'
}

watch(
  [
    () => props.nodes,
    () => props.edges,
    () => props.selectedId,
    () => props.relatedIds,
    edgeStyle,
    isolateSelected,
    expandAllCols,
    searchQuery,
    expandedMap,
    visibleLayers,
  ],
  () => rebuildGraph(false),
  { deep: true },
)

watch(focusFactId, () => {
  loadSavedPositions()
  rebuildGraph(true)
})

let themeObserver: MutationObserver | null = null
function syncTheme() {
  colorMode.value = document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light'
}

onMounted(() => {
  syncTheme()
  themeObserver = new MutationObserver(syncTheme)
  themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
  loadSavedPositions()
  rebuildGraph(true)
})

onUnmounted(() => {
  themeObserver?.disconnect()
})
</script>

<template>
  <div class="canvas-card card">
    <!-- Top Controls Bar -->
    <div class="canvas-topbar">
      <div class="preset-group" role="group" aria-label="Bố cục sơ đồ tự động">
        <button type="button" class="pbtn" :class="{ active: layoutPreset === 'erd' }" @click="switchPreset('erd')">
          🗂 ERD (Dim ↔ Fact)
        </button>
        <button type="button" class="pbtn" :class="{ active: layoutPreset === 'star' }" @click="switchPreset('star')">
          ⭐ Star Schema
        </button>
        <button type="button" class="pbtn" :class="{ active: layoutPreset === 'dag' }" @click="switchPreset('dag')">
          🔀 Luồng 4 tầng (DAG)
        </button>
        <button type="button" class="pbtn" :class="{ active: layoutPreset === 'grid' }" @click="switchPreset('grid')">
          📐 Lưới (Grid)
        </button>
      </div>

      <div class="right-tools">
        <select
          v-if="layoutPreset === 'star' && factNodes.length > 0"
          id="canvas-star-fact"
          v-model="focusFactId"
          aria-label="Chọn Fact trung tâm"
          class="tool-select"
        >
          <option v-for="f in factNodes" :key="f.id" :value="f.id">Trung tâm: {{ f.label }}</option>
        </select>

        <select id="canvas-edge-style" v-model="edgeStyle" aria-label="Kiểu đường nối" class="tool-select">
          <option value="smoothstep">Đường vuông góc (ERD)</option>
          <option value="default">Đường cong mượt (Bezier)</option>
          <option value="straight">Đường thẳng</option>
        </select>

        <input
          id="canvas-search"
          v-model="searchQuery"
          type="search"
          aria-label="Tìm và nhảy tới bảng"
          placeholder="Tìm bảng / cột + Enter..."
          class="tool-search"
          @keydown.enter.prevent="jumpSearch"
        />
      </div>
    </div>

    <!-- Secondary Filter Strip -->
    <div class="canvas-subbar">
      <div class="layer-checks">
        <label v-for="l in layerDefs" :key="l.key" class="chip-opt">
          <input v-model="visibleLayers[l.key]" type="checkbox" />
          <span class="dot" :style="{ background: l.color }" />
          <span>{{ l.label }}</span>
        </label>
      </div>

      <div class="behavior-opts">
        <label class="chip-opt">
          <input v-model="expandAllCols" type="checkbox" @change="expandedMap = {}" />
          <span>Mở rộng cột</span>
        </label>
        <label class="chip-opt" :class="{ activeOpt: isolateSelected }">
          <input v-model="isolateSelected" type="checkbox" :disabled="!selectedId" />
          <span>Chỉ nhánh đang chọn</span>
        </label>
        <label class="chip-opt">
          <input v-model="snapToGrid" type="checkbox" />
          <span>Bám lưới</span>
        </label>
        <button type="button" class="btn btn-sm" @click="fitView({ duration: 250, padding: 0.16 })">
          ⊡ Vừa khung
        </button>
        <button type="button" class="btn btn-sm" title="Xóa vị trí kéo tay và xếp lại gọn" @click="resetPositions">
          ↺ Xếp lại
        </button>
      </div>
    </div>

    <!-- Interactive @xyflow/vue Stage -->
    <div class="flow-stage">
      <VueFlow
        v-model:nodes="flowNodes"
        v-model:edges="flowEdges"
        :force-color-mode="colorMode"
        :min-zoom="0.15"
        :max-zoom="2"
        :snap-to-grid="snapToGrid"
        :snap-grid="[16, 16]"
        fit-view
        @node-click="onNodeClick"
        @node-drag-stop="onNodeDragStop"
        @pane-click="onPaneClick"
      >
        <template #node-dbtable="nodeProps">
          <TableNodeCard v-bind="nodeProps" />
        </template>

        <Background :gap="20" :size="1.2" />
        <Controls position="bottom-left" />
        <MiniMap :node-color="miniMapColor" pannable zoomable position="bottom-right" />

        <Panel position="top-right" class="hint-panel">
          Kéo bảng tự do · Lăn chuột để Zoom · Nhấp đúp để phóng cận bảng
        </Panel>
      </VueFlow>
    </div>
  </div>
</template>

<style scoped>
.canvas-card {
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.canvas-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.preset-group {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 4px;
  padding: 3px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--surface-2);
}
.pbtn {
  border: none;
  background: transparent;
  color: var(--text-muted);
  padding: 6px 11px;
  border-radius: 5px;
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}
.pbtn:hover {
  color: var(--text);
}
.pbtn.active {
  background: var(--surface);
  color: var(--accent);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.08);
}
.right-tools {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.tool-select,
.tool-search {
  padding: 6px 10px;
  font-size: 12.5px;
}
.tool-search {
  min-width: 195px;
}
.canvas-subbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding-top: 6px;
  border-top: 1px dashed var(--border);
}
.layer-checks,
.behavior-opts {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}
.chip-opt {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 9px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  font-size: 12px;
  cursor: pointer;
}
.chip-opt.activeOpt {
  border-color: var(--accent);
  background: var(--accent-soft);
  color: var(--accent);
}
.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.flow-stage {
  height: 640px;
  width: 100%;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  overflow: hidden;
  background: var(--bg);
}
.hint-panel {
  font-size: 11.5px;
  color: var(--text-muted);
  background: var(--surface);
  border: 1px solid var(--border);
  padding: 4px 10px;
  border-radius: 999px;
  opacity: 0.9;
}
</style>
