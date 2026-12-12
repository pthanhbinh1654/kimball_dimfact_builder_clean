<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { extractApiError, lineageApi, type LineageGraph, type LineageNode } from '@/api/v2'
import LineageBusMatrix from '@/components/lineage/LineageBusMatrix.vue'
import LineageCanvasView from '@/components/lineage/LineageCanvasView.vue'
import LineageInspector from '@/components/lineage/LineageInspector.vue'
import { buildMermaidDiagram, computeFlowTrace } from '@/components/lineage/lineageLayout'

type ViewMode = 'canvas' | 'matrix' | 'kanban'

const graph = ref<LineageGraph>({
  nodes: [],
  edges: [],
  summary: { source: 0, staging: 0, dimension: 0, fact: 0 },
})
const loading = ref(false)
const errorMsg = ref('')
const selectedId = ref<string | null>(null)
const viewMode = ref<ViewMode>('canvas')
const searchQuery = ref('')
const showMermaid = ref(false)
const copiedMermaid = ref(false)

const viewTabs: Array<{ key: ViewMode; label: string; hint: string }> = [
  { key: 'canvas', label: '🎨 Canvas Tương tác (ERD / Star / DAG)', hint: 'Kéo thả bảng tự do, zoom chuột, minimap, đổi kiểu đường nối' },
  { key: 'matrix', label: '📊 Ma trận Bus (Kimball)', hint: 'Ma trận giao nhau Fact × Dimension chuẩn Kimball' },
  { key: 'kanban', label: '📋 Danh sách 4 Tầng', hint: 'Danh sách gom nhóm 4 cột nhanh gọn' },
]

const columnsConfig: Array<{ key: LineageNode['layer']; title: string; subtitle: string }> = [
  { key: 'source', title: '1. Bảng nguồn', subtitle: 'Dữ liệu gốc từ DB' },
  { key: 'staging', title: '2. Staging', subtitle: 'Làm sạch 1-1' },
  { key: 'dimension', title: '3. Dimension', subtitle: 'Bảng danh mục' },
  { key: 'fact', title: '4. Fact', subtitle: 'Bảng giao dịch / chỉ số' },
]

const nodesByLayer = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  const map: Record<LineageNode['layer'], LineageNode[]> = { source: [], staging: [], dimension: [], fact: [] }
  for (const n of graph.value.nodes) {
    if (q && !n.label.toLowerCase().includes(q) && !n.columns.some((c) => c.toLowerCase().includes(q))) continue
    map[n.layer].push(n)
  }
  return map
})

const selectedNode = computed(() => graph.value.nodes.find((n) => n.id === selectedId.value) || null)

const relatedIds = computed(() => {
  const set = new Set<string>()
  if (!selectedId.value) return set
  set.add(selectedId.value)
  const { up, down } = computeFlowTrace(selectedId.value, graph.value.edges)
  for (const id of up) set.add(id)
  for (const id of down) set.add(id)
  return set
})

const directUpstream = computed(() => {
  if (!selectedId.value) return []
  return graph.value.edges
    .filter((e) => e.to === selectedId.value)
    .map((e) => ({
      id: e.from,
      label: graph.value.nodes.find((n) => n.id === e.from)?.label || e.from,
      keys: e.keys || [],
    }))
})

const directDownstream = computed(() => {
  if (!selectedId.value) return []
  return graph.value.edges
    .filter((e) => e.from === selectedId.value)
    .map((e) => ({
      id: e.to,
      label: graph.value.nodes.find((n) => n.id === e.to)?.label || e.to,
      keys: e.keys || [],
    }))
})

const mermaidCode = computed(() => buildMermaidDiagram(graph.value, viewMode.value))

function toggleSelect(id: string | null) {
  selectedId.value = id
}

async function copyMermaid() {
  try {
    await navigator.clipboard.writeText(mermaidCode.value)
    copiedMermaid.value = true
    setTimeout(() => {
      copiedMermaid.value = false
    }, 1800)
  } catch {
    showMermaid.value = true
  }
}

async function loadLineage() {
  loading.value = true
  errorMsg.value = ''
  try {
    const { data } = await lineageApi.get()
    graph.value = data
  } catch (err) {
    errorMsg.value = extractApiError(err)
  } finally {
    loading.value = false
  }
}

onMounted(loadLineage)
</script>

<template>
  <section class="lineage-page">
    <div class="page-head">
      <div>
        <h1>4. Sơ đồ &amp; Kiến trúc Dữ liệu (Lineage / ERD)</h1>
        <p class="muted">
          Tự động phân tích từ SQLGlot AST. Kéo thả từng bảng tự do trên Canvas, zoom/pan mượt, bật Minimap hoặc chuyển sang Ma trận Kimball.
        </p>
      </div>
      <div class="row-actions">
        <button v-if="selectedId" type="button" class="btn btn-sm" @click="selectedId = null">Bỏ chọn</button>
        <button v-if="graph.nodes.length > 0" type="button" class="btn btn-sm" @click="showMermaid = !showMermaid">
          {{ showMermaid ? 'Ẩn mã Mermaid' : '📋 Mã Mermaid' }}
        </button>
        <button type="button" class="btn btn-sm" :disabled="loading" @click="loadLineage">
          {{ loading ? 'Đang tải...' : '↻ Làm mới' }}
        </button>
      </div>
    </div>

    <div v-if="errorMsg" class="alert alert-error">{{ errorMsg }}</div>

    <div class="summary-strip">
      <div class="stat-card"><span class="muted">Bảng nguồn</span><strong>{{ graph.summary.source }}</strong></div>
      <div class="stat-card"><span class="muted">Staging</span><strong>{{ graph.summary.staging }}</strong></div>
      <div class="stat-card"><span class="muted">Dimension</span><strong>{{ graph.summary.dimension }}</strong></div>
      <div class="stat-card"><span class="muted">Fact</span><strong>{{ graph.summary.fact }}</strong></div>
    </div>

    <div v-if="graph.nodes.length === 0 && !loading" class="card muted">
      Chưa có mô hình nào để vẽ sơ đồ. Hãy tạo Staging / Dimension / Fact ở <RouterLink to="/models">Bước 2: Mô hình</RouterLink>.
    </div>

    <template v-else>
      <div class="mode-bar">
        <div class="mode-tabs" role="tablist" aria-label="Chế độ hiển thị sơ đồ">
          <button
            v-for="tab in viewTabs"
            :key="tab.key"
            type="button"
            role="tab"
            class="mode-tab"
            :aria-selected="viewMode === tab.key"
            :class="{ active: viewMode === tab.key }"
            :title="tab.hint"
            @click="viewMode = tab.key"
          >
            {{ tab.label }}
          </button>
        </div>
        <input
          v-if="viewMode === 'kanban'"
          id="lineage-search"
          v-model="searchQuery"
          type="search"
          aria-label="Tìm bảng hoặc cột"
          placeholder="Tìm tên bảng hoặc tên cột..."
          class="search-input"
        />
      </div>

      <div v-if="showMermaid" class="card mermaid-box">
        <div class="mermaid-head">
          <strong>Mã Mermaid ({{ viewMode === 'kanban' ? 'flowchart LR' : 'erDiagram' }})</strong>
          <button type="button" class="btn btn-sm btn-primary" @click="copyMermaid">
            {{ copiedMermaid ? '✓ Đã sao chép' : 'Sao chép mã' }}
          </button>
        </div>
        <pre class="sql-box mermaid-pre">{{ mermaidCode }}</pre>
      </div>

      <LineageCanvasView
        v-if="viewMode === 'canvas'"
        :nodes="graph.nodes"
        :edges="graph.edges"
        :selected-id="selectedId"
        :related-ids="relatedIds"
        @select="toggleSelect"
      />
      <LineageBusMatrix
        v-else-if="viewMode === 'matrix'"
        :nodes="graph.nodes"
        :edges="graph.edges"
        :selected-id="selectedId"
        @select="(id) => toggleSelect(selectedId === id ? null : id)"
      />
      <div v-else class="lineage-board">
        <div v-for="col in columnsConfig" :key="col.key" class="lane card">
          <div class="lane-head">
            <h2>{{ col.title }}</h2>
            <span class="muted">{{ col.subtitle }}</span>
          </div>
          <div class="lane-nodes">
            <button
              v-for="node in nodesByLayer[col.key]"
              :key="node.id"
              type="button"
              class="node-card"
              :class="[
                `layer-${node.layer}`,
                {
                  selected: selectedId === node.id,
                  highlighted: selectedId !== null && relatedIds.has(node.id),
                  dimmed: selectedId !== null && !relatedIds.has(node.id),
                },
              ]"
              @click="toggleSelect(selectedId === node.id ? null : node.id)"
            >
              <strong>{{ node.label }}</strong>
              <span v-if="node.columns.length > 0" class="muted">{{ node.columns.length }} cột</span>
            </button>
            <p v-if="nodesByLayer[col.key].length === 0" class="muted" style="font-size: 12.5px">Không có bảng phù hợp</p>
          </div>
        </div>
      </div>
    </template>

    <LineageInspector
      v-if="selectedNode"
      :node="selectedNode"
      :upstream="directUpstream"
      :downstream="directDownstream"
      @select="(id) => (selectedId = id)"
    />
  </section>
</template>

<style scoped>
.page-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 14px; flex-wrap: wrap; margin-bottom: 16px; }
.summary-strip { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 14px; }
.stat-card { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px 16px; display: flex; flex-direction: column; gap: 2px; }
.stat-card strong { font-size: 24px; }
.mode-bar { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 14px; }
.mode-tabs { display: inline-flex; flex-wrap: wrap; gap: 4px; padding: 4px; border-radius: var(--radius); border: 1px solid var(--border); background: var(--surface); }
.mode-tab { border: none; background: transparent; color: var(--text-muted); padding: 7px 13px; border-radius: var(--radius-sm); font-size: 13px; font-weight: 600; cursor: pointer; transition: background 0.14s ease, color 0.14s ease; }
.mode-tab:hover { color: var(--text); background: var(--surface-2); }
.mode-tab.active { background: var(--accent-soft); color: var(--accent); }
.search-input { min-width: 240px; padding: 7px 11px; font-size: 13px; }
.mermaid-box { margin-bottom: 14px; padding: 12px 14px; }
.mermaid-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 8px; }
.mermaid-pre { max-height: 220px; margin: 0; }
.lineage-board { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; align-items: start; }
.lane-head { margin-bottom: 12px; }
.lane-head h2 { font-size: 14.5px; }
.lane-nodes { display: flex; flex-direction: column; gap: 8px; }
.node-card { width: 100%; text-align: left; padding: 10px 12px; border-radius: var(--radius-sm); border: 1px solid var(--border); border-left: 4px solid var(--accent); background: var(--surface-2); color: var(--text); cursor: pointer; display: flex; flex-direction: column; gap: 2px; transition: opacity 0.15s ease, transform 0.15s ease, border-color 0.15s ease; }
.node-card strong { font-size: 13px; word-break: break-word; }
.node-card.layer-source { border-left-color: #64748b; }
.node-card.layer-staging { border-left-color: #2563eb; }
.node-card.layer-dimension { border-left-color: #16a34a; }
.node-card.layer-fact { border-left-color: #d97706; }
.node-card.selected { border-color: var(--accent); background: var(--accent-soft); transform: translateY(-1px); }
.node-card.highlighted:not(.selected) { border-color: var(--accent); }
.node-card.dimmed { opacity: 0.35; }
@media (max-width: 1020px) {
  .lineage-board, .summary-strip { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 640px) {
  .lineage-board { grid-template-columns: 1fr; }
}
</style>
