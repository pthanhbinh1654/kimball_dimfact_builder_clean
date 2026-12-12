<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  Background,
  Controls,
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
import TableNodeCard, {
  type RelationRole,
  type TableFlowNode,
  type TableNodeData,
} from '@/components/lineage/TableNodeCard.vue'
import {
  buildFlowEdges,
  computeActiveCols,
  computeFlowTrace,
  computeSmartPositions,
  estimateNodeHeight,
  type EdgeStyle,
  type LayoutPreset,
  type PointMap,
} from '@/components/lineage/lineageLayout'

const props = defineProps<{
  nodes: LineageNode[]
  edges: LineageEdge[]
  selectedId: string | null
  relatedIds: Set<string>
}>()

const emit = defineEmits<{ select: [id: string | null] }>()
const { fitView } = setupVueFlow()

const layoutPreset = ref<LayoutPreset>('erd')
const direction = ref<'LR' | 'TB'>('LR')
const edgeStyle = ref<EdgeStyle>('smoothstep')
const focusFactId = ref('')
const isolateSelected = ref(false)
const snapToGrid = ref(true)
const expandAllCols = ref(true)
const isFullscreen = ref(false)
const hoveredId = ref<string | null>(null)
const searchQuery = ref('')
const expandedMap = ref<Record<string, boolean>>({})
const savedPositions = ref<PointMap>({})
const colorMode = ref<ColorMode>('light')

const visibleLayers = ref<Record<LineageNode['layer'], boolean>>({
  source: false,
  staging: false,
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

const activeFocusId = computed(() => props.selectedId || hoveredId.value)
const flowTrace = computed(() => computeFlowTrace(activeFocusId.value, props.edges))

const degreeMap = computed(() => {
  const inCnt = new Map<string, number>()
  const outCnt = new Map<string, number>()
  for (const e of props.edges) {
    outCnt.set(e.from, (outCnt.get(e.from) || 0) + 1)
    inCnt.set(e.to, (inCnt.get(e.to) || 0) + 1)
  }
  return { inCnt, outCnt }
})

function storageKey(): string {
  return `dimfact_v2_xypos_${layoutPreset.value}_${direction.value}_${layoutPreset.value === 'star' ? focusFactId.value : 'all'}`
}

function loadSavedPositions() {
  try {
    const raw = localStorage.getItem(storageKey())
    savedPositions.value = raw ? (JSON.parse(raw) as PointMap) : {}
  } catch (err) {
    console.debug('Resetting unreadable lineage positions:', err)
    savedPositions.value = {}
  }
}

function persistPositions() {
  try {
    localStorage.setItem(storageKey(), JSON.stringify(savedPositions.value))
  } catch (err) {
    console.debug('Could not persist lineage positions:', err)
  }
}

function toggleFullscreen() {
  isFullscreen.value = !isFullscreen.value
  nextTick(() => setTimeout(() => fitView({ duration: 260, padding: 0.24, maxZoom: 1.35 }), 50))
}

function switchPreset(preset: LayoutPreset) {
  layoutPreset.value = preset
  if (preset === 'dag') {
    visibleLayers.value = { source: true, staging: true, dimension: true, fact: true }
    expandAllCols.value = false
  } else if (preset === 'erd') {
    visibleLayers.value = { source: false, staging: false, dimension: true, fact: true }
    expandAllCols.value = true
  } else {
    visibleLayers.value = { source: false, staging: true, dimension: true, fact: true }
    expandAllCols.value = true
  }
  expandedMap.value = {}
  loadSavedPositions()
  rebuildGraph(true)
}

function toggleDirection() {
  direction.value = direction.value === 'LR' ? 'TB' : 'LR'
  loadSavedPositions()
  rebuildGraph(true)
}

function autoPackNoOverlap() {
  savedPositions.value = {}
  localStorage.removeItem(storageKey())
  rebuildGraph(true)
}

function toggleNodeExpand(id: string) {
  const cur = expandedMap.value[id] ?? expandAllCols.value
  expandedMap.value = { ...expandedMap.value, [id]: !cur }
  if (Object.keys(savedPositions.value).length === 0) rebuildGraph(false)
}

function focusSingleNode(id: string) {
  emit('select', id)
  fitView({ nodes: [{ id }], duration: 260, padding: 0.42 })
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

function computeVisibleLineageNodes(): LineageNode[] {
  let list = props.nodes.filter((n) => visibleLayers.value[n.layer])
  if (layoutPreset.value === 'star' && focusFactId.value) {
    const allowed = new Set<string>([focusFactId.value])
    for (const e of props.edges) if (e.to === focusFactId.value) allowed.add(e.from)
    list = list.filter((n) => allowed.has(n.id))
  }
  if (isolateSelected.value && props.selectedId) {
    list = list.filter((n) => props.relatedIds.has(n.id))
  }
  return list
}

const flowNodes = ref<TableFlowNode[]>([])
const flowEdges = ref<Edge[]>([])

function rebuildGraph(runFit = false) {
  const list = computeVisibleLineageNodes()
  const heightOf = (n: LineageNode) => estimateNodeHeight(n, expandedMap.value, expandAllCols.value)
  const autoPos = computeSmartPositions(list, props.edges, {
    layoutPreset: layoutPreset.value,
    direction: direction.value,
    focusFactId: focusFactId.value,
    heightOf,
  })
  const visibleIds = new Set(list.map((n) => n.id))
  const q = searchQuery.value.trim().toLowerCase()
  const focus = activeFocusId.value

  flowNodes.value = list.map((n) => {
    const isExpanded = expandedMap.value[n.id] ?? expandAllCols.value
    const matchesSearch =
      !q || n.label.toLowerCase().includes(q) || n.columns.some((c) => c.toLowerCase().includes(q))

    let relationRole: RelationRole = 'none'
    if (focus === n.id) relationRole = 'self'
    else if (focus && flowTrace.value.up.has(n.id)) relationRole = 'upstream'
    else if (focus && flowTrace.value.down.has(n.id)) relationRole = 'downstream'

    return {
      id: n.id,
      type: 'dbtable',
      position: savedPositions.value[n.id] || autoPos[n.id] || { x: 40, y: 40 },
      sourcePosition: direction.value === 'TB' ? Position.Bottom : Position.Right,
      targetPosition: direction.value === 'TB' ? Position.Top : Position.Left,
      data: {
        lineage: n,
        expanded: isExpanded,
        direction: direction.value,
        relationRole,
        isDimmed: (focus !== null && relationRole === 'none') || (Boolean(q) && !matchesSearch),
        inCount: degreeMap.value.inCnt.get(n.id) || 0,
        outCount: degreeMap.value.outCnt.get(n.id) || 0,
        activeCols: computeActiveCols(n.id, focus, flowTrace.value, props.edges),
        onToggleExpand: toggleNodeExpand,
        onFocusNode: focusSingleNode,
        onHoverNode: (id: string | null) => {
          hoveredId.value = id
        },
      },
    }
  })

  flowEdges.value = buildFlowEdges(props.nodes, props.edges, visibleIds, {
    focus,
    trace: flowTrace.value,
    layoutPreset: layoutPreset.value,
    edgeStyle: edgeStyle.value,
  })

  if (runFit) {
    nextTick(() => setTimeout(() => fitView({ duration: 260, padding: 0.24, maxZoom: 1.35 }), 40))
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

function miniMapColor(node: Node): string {
  const layer = (node.data as unknown as TableNodeData | undefined)?.lineage?.layer
  if (layer === 'fact') return '#d97706'
  if (layer === 'dimension') return '#16a34a'
  if (layer === 'staging') return '#2563eb'
  return '#64748b'
}

function onKeyDown(ev: KeyboardEvent) {
  if (ev.key === 'Escape' && isFullscreen.value) toggleFullscreen()
}

watch(
  [
    () => props.nodes,
    () => props.edges,
    () => props.selectedId,
    () => props.relatedIds,
    hoveredId,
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
const syncTheme = () => {
  colorMode.value = document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light'
}

onMounted(() => {
  syncTheme()
  themeObserver = new MutationObserver(syncTheme)
  themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
  window.addEventListener('keydown', onKeyDown)
  loadSavedPositions()
  rebuildGraph(true)
})

onUnmounted(() => {
  themeObserver?.disconnect()
  window.removeEventListener('keydown', onKeyDown)
})
</script>

<template>
  <div class="canvas-card card" :class="{ fullscreen: isFullscreen }">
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
          📐 Lưới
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
        <button
          v-if="layoutPreset === 'dag' || layoutPreset === 'erd'"
          type="button"
          class="btn btn-sm"
          title="Đổi hướng dòng chảy dữ liệu"
          @click="toggleDirection"
        >
          {{ direction === 'LR' ? '➡ Trái → Phải' : '⬇ Trên → Dưới' }}
        </button>
        <select id="canvas-edge-style" v-model="edgeStyle" aria-label="Kiểu đường nối" class="tool-select">
          <option value="smoothstep">Đường vuông góc (ERD)</option>
          <option value="default">Đường cong mượt</option>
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
        <button
          type="button"
          class="btn btn-sm"
          :class="{ 'btn-primary': isFullscreen }"
          :title="isFullscreen ? 'Thoát toàn màn hình (Esc)' : 'Mở rộng toàn màn hình'"
          @click="toggleFullscreen"
        >
          {{ isFullscreen ? '✕ Thoát toàn màn hình' : '⛶ Toàn màn hình' }}
        </button>
      </div>
    </div>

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
          <input v-model="expandAllCols" type="checkbox" @change="expandedMap = {}; rebuildGraph(true)" />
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
        <button type="button" class="btn btn-sm" @click="fitView({ duration: 250, padding: 0.24, maxZoom: 1.35 })">
          ⊡ Vừa khung
        </button>
        <button
          type="button"
          class="btn btn-sm"
          title="Tự sắp xếp tối ưu bằng thuật toán Dagre (không chồng lấn)"
          @click="autoPackNoOverlap"
        >
          ✨ Tự xếp gọn
        </button>
      </div>
    </div>

    <div class="flow-stage">
      <VueFlow
        v-model:nodes="flowNodes"
        v-model:edges="flowEdges"
        :force-color-mode="colorMode"
        :min-zoom="0.12"
        :max-zoom="2.2"
        :snap-to-grid="snapToGrid"
        :snap-grid="[16, 16]"
        fit-view
        @node-click="onNodeClick"
        @node-drag-stop="onNodeDragStop"
        @pane-click="emit('select', null)"
      >
        <template #node-dbtable="nodeProps"><TableNodeCard v-bind="nodeProps" /></template>
        <Background :gap="20" :size="1.2" />
        <Controls position="bottom-left" />
        <MiniMap :node-color="miniMapColor" pannable zoomable position="bottom-right" />
        <Panel position="top-left" class="legend-panel">
          <span class="leg-item"><i class="leg-dot up" /> Nguồn vào (Input)</span>
          <span class="leg-item"><i class="leg-dot self" /> Đang xem</span>
          <span class="leg-item"><i class="leg-dot down" /> Đầu ra (Output)</span>
        </Panel>
        <Panel position="top-right" class="hint-panel">
          Di chuột / bấm bảng để soi Input → Output · Kéo tự do · Lăn chuột Zoom
        </Panel>
      </VueFlow>
    </div>
  </div>
</template>

<style scoped>
.canvas-card { padding: 12px; display: flex; flex-direction: column; gap: 10px; }
.canvas-card.fullscreen { position: fixed; inset: 0; z-index: 9999; width: 100vw; height: 100vh; max-width: none; border-radius: 0; border: none; margin: 0; background: var(--surface); }
.canvas-topbar { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.preset-group { display: inline-flex; flex-wrap: wrap; gap: 4px; padding: 3px; border-radius: var(--radius-sm); border: 1px solid var(--border); background: var(--surface-2); }
.pbtn { border: none; background: transparent; color: var(--text-muted); padding: 6px 11px; border-radius: 5px; font-size: 12.5px; font-weight: 600; cursor: pointer; }
.pbtn:hover { color: var(--text); }
.pbtn.active { background: var(--surface); color: var(--accent); box-shadow: 0 1px 2px rgba(0, 0, 0, 0.08); }
.right-tools, .layer-checks, .behavior-opts { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.tool-select, .tool-search { padding: 5px 9px; font-size: 12.5px; width: auto; }
.tool-search { width: 195px; min-width: 170px; }
.canvas-subbar { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; padding-top: 6px; border-top: 1px dashed var(--border); }
.chip-opt { display: inline-flex; align-items: center; gap: 5px; padding: 4px 9px; border-radius: 999px; border: 1px solid var(--border); background: var(--surface-2); font-size: 12px; cursor: pointer; }
.chip-opt.activeOpt { border-color: var(--accent); background: var(--accent-soft); color: var(--accent); }
.dot { width: 8px; height: 8px; border-radius: 50%; }
.flow-stage { height: calc(100vh - 280px); min-height: 580px; width: 100%; border: 1px solid var(--border); border-radius: var(--radius-sm); overflow: hidden; background: var(--bg); }
.canvas-card.fullscreen .flow-stage { flex: 1; height: auto; min-height: 0; }
.legend-panel { display: inline-flex; align-items: center; gap: 12px; padding: 5px 12px; border-radius: 999px; background: var(--surface); border: 1px solid var(--border); font-size: 11.5px; font-weight: 600; box-shadow: 0 2px 8px rgba(0, 0, 0, 0.08); }
.leg-item { display: inline-flex; align-items: center; gap: 5px; }
.leg-dot { width: 9px; height: 9px; border-radius: 50%; display: inline-block; }
.leg-dot.up { background: #059669; }
.leg-dot.self { background: #2563eb; }
.leg-dot.down { background: #d97706; }
.hint-panel { font-size: 11.5px; color: var(--text-muted); background: var(--surface); border: 1px solid var(--border); padding: 4px 10px; border-radius: 999px; opacity: 0.92; }
</style>
