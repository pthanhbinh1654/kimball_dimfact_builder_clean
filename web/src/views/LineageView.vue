<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { extractApiError, lineageApi, type LineageGraph, type LineageNode } from '@/api/v2'
import LineageBusMatrix from '@/components/lineage/LineageBusMatrix.vue'
import LineageDagView from '@/components/lineage/LineageDagView.vue'
import LineageErdView from '@/components/lineage/LineageErdView.vue'

type ViewMode = 'dag' | 'erd' | 'matrix' | 'kanban'

const graph = ref<LineageGraph>({
  nodes: [],
  edges: [],
  summary: { source: 0, staging: 0, dimension: 0, fact: 0 },
})
const loading = ref(false)
const errorMsg = ref('')
const selectedId = ref<string | null>(null)
const viewMode = ref<ViewMode>('dag')
const searchQuery = ref('')
const showMermaid = ref(false)
const copiedMermaid = ref(false)

const viewTabs: Array<{ key: ViewMode; label: string; hint: string }> = [
  { key: 'dag', label: '🔀 Sơ đồ luồng (DAG)', hint: 'Mũi tên luồng dữ liệu 4 tầng' },
  { key: 'erd', label: '⭐ Star Schema / ERD', hint: 'Bảng + cột + đường nối 1-N kiểu DBeaver / Power BI' },
  { key: 'matrix', label: '📊 Ma trận Bus (Kimball)', hint: 'Ma trận giao nhau Fact × Dimension' },
  { key: 'kanban', label: '📋 4 Tầng (Kanban)', hint: 'Danh sách gom nhóm 4 cột gọn nhẹ' },
]

const columnsConfig: Array<{ key: LineageNode['layer']; title: string; subtitle: string }> = [
  { key: 'source', title: '1. Bảng nguồn', subtitle: 'Dữ liệu gốc từ DB' },
  { key: 'staging', title: '2. Staging', subtitle: 'Làm sạch 1-1' },
  { key: 'dimension', title: '3. Dimension', subtitle: 'Bảng danh mục' },
  { key: 'fact', title: '4. Fact', subtitle: 'Bảng giao dịch / chỉ số' },
]

const nodesByLayer = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  const map: Record<LineageNode['layer'], LineageNode[]> = {
    source: [],
    staging: [],
    dimension: [],
    fact: [],
  }
  for (const n of graph.value.nodes) {
    if (q && !n.label.toLowerCase().includes(q) && !n.columns.some((c) => c.toLowerCase().includes(q))) {
      continue
    }
    map[n.layer].push(n)
  }
  return map
})

const selectedNode = computed(() => graph.value.nodes.find((n) => n.id === selectedId.value) || null)

const relatedIds = computed(() => {
  const set = new Set<string>()
  if (!selectedId.value) return set
  set.add(selectedId.value)
  const walk = (dir: 'up' | 'down') => {
    const stack = [selectedId.value as string]
    while (stack.length) {
      const cur = stack.pop()!
      for (const e of graph.value.edges) {
        const next = dir === 'up' ? (e.to === cur ? e.from : null) : e.from === cur ? e.to : null
        if (next && !set.has(next)) {
          set.add(next)
          stack.push(next)
        }
      }
    }
  }
  walk('up')
  walk('down')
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

const mermaidCode = computed(() => {
  if (viewMode.value === 'erd' || viewMode.value === 'matrix') {
    const lines = ['erDiagram']
    const marts = graph.value.nodes.filter((n) => n.layer === 'dimension' || n.layer === 'fact')
    const martIds = new Set(marts.map((m) => m.id))
    for (const m of marts) {
      lines.push(`    ${m.name} {`)
      for (const col of m.columns.slice(0, 12)) {
        const role = col.endsWith('_sk') ? 'PK' : col.endsWith('_id') ? 'FK' : ''
        lines.push(`        string ${col}${role ? ` ${role}` : ''}`)
      }
      lines.push('    }')
    }
    for (const e of graph.value.edges) {
      if (!martIds.has(e.from) || !martIds.has(e.to)) continue
      const a = graph.value.nodes.find((n) => n.id === e.from)?.name
      const b = graph.value.nodes.find((n) => n.id === e.to)?.name
      if (a && b) {
        const lbl = e.keys && e.keys.length > 0 ? e.keys[0] : 'rel'
        lines.push(`    ${a} ||--o{ ${b} : "${lbl}"`)
      }
    }
    return lines.join('\n')
  }
  const lines = ['flowchart LR']
  const safeId = (id: string) => id.replace(/[^a-zA-Z0-9_]/g, '_')
  for (const n of graph.value.nodes) {
    lines.push(`    ${safeId(n.id)}["${n.label}"]`)
  }
  for (const e of graph.value.edges) {
    lines.push(`    ${safeId(e.from)} --> ${safeId(e.to)}`)
  }
  return lines.join('\n')
})

function toggleSelect(id: string) {
  selectedId.value = selectedId.value === id ? null : id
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
          Tự động phân tích từ SQLGlot AST. Chuyển đổi linh hoạt giữa <strong>Sơ đồ DAG</strong>, <strong>Star Schema / ERD</strong>, <strong>Ma trận Kimball</strong> và <strong>4 Tầng</strong>.
        </p>
      </div>
      <div class="row-actions">
        <button v-if="selectedId" type="button" class="btn btn-sm" @click="selectedId = null">Bỏ chọn</button>
        <button
          v-if="graph.nodes.length > 0"
          type="button"
          class="btn btn-sm"
          @click="showMermaid = !showMermaid"
        >
          {{ showMermaid ? 'Ẩn mã Mermaid' : '📋 Mã Mermaid' }}
        </button>
        <button type="button" class="btn btn-sm" :disabled="loading" @click="loadLineage">
          {{ loading ? 'Đang tải...' : '↻ Làm mới' }}
        </button>
      </div>
    </div>

    <div v-if="errorMsg" class="alert alert-error">{{ errorMsg }}</div>

    <!-- Summary Strip -->
    <div class="summary-strip">
      <div class="stat-card">
        <span class="muted">Bảng nguồn</span>
        <strong>{{ graph.summary.source }}</strong>
      </div>
      <div class="stat-card">
        <span class="muted">Staging</span>
        <strong>{{ graph.summary.staging }}</strong>
      </div>
      <div class="stat-card">
        <span class="muted">Dimension</span>
        <strong>{{ graph.summary.dimension }}</strong>
      </div>
      <div class="stat-card">
        <span class="muted">Fact</span>
        <strong>{{ graph.summary.fact }}</strong>
      </div>
    </div>

    <div v-if="graph.nodes.length === 0 && !loading" class="card muted">
      Chưa có mô hình nào để vẽ sơ đồ. Hãy tạo Staging / Dimension / Fact ở <RouterLink to="/models">Bước 2: Mô hình</RouterLink>.
    </div>

    <template v-else>
      <!-- Mode Switcher + Search -->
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
          v-if="viewMode === 'dag' || viewMode === 'kanban'"
          id="lineage-search"
          v-model="searchQuery"
          type="search"
          aria-label="Tìm bảng hoặc cột"
          placeholder="Tìm tên bảng hoặc tên cột..."
          class="search-input"
        />
      </div>

      <!-- Optional Mermaid Export Drawer -->
      <div v-if="showMermaid" class="card mermaid-box">
        <div class="mermaid-head">
          <strong>Mã Mermaid ({{ viewMode === 'erd' || viewMode === 'matrix' ? 'erDiagram' : 'flowchart LR' }})</strong>
          <button type="button" class="btn btn-sm btn-primary" @click="copyMermaid">
            {{ copiedMermaid ? '✓ Đã sao chép' : 'Sao chép mã' }}
          </button>
        </div>
        <pre class="sql-box mermaid-pre">{{ mermaidCode }}</pre>
      </div>

      <!-- VIEW 1: Interactive SVG DAG -->
      <LineageDagView
        v-if="viewMode === 'dag'"
        :nodes="graph.nodes"
        :edges="graph.edges"
        :selected-id="selectedId"
        :related-ids="relatedIds"
        :search-query="searchQuery"
        @select="toggleSelect"
      />

      <!-- VIEW 2: Star Schema / Database ERD -->
      <LineageErdView
        v-else-if="viewMode === 'erd'"
        :nodes="graph.nodes"
        :edges="graph.edges"
        :selected-id="selectedId"
        @select="toggleSelect"
      />

      <!-- VIEW 3: Kimball Bus Matrix -->
      <LineageBusMatrix
        v-else-if="viewMode === 'matrix'"
        :nodes="graph.nodes"
        :edges="graph.edges"
        :selected-id="selectedId"
        @select="toggleSelect"
      />

      <!-- VIEW 4: 4-Column Kanban Board -->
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
              @click="toggleSelect(node.id)"
            >
              <strong>{{ node.label }}</strong>
              <span v-if="node.columns.length > 0" class="muted">{{ node.columns.length }} cột</span>
            </button>
            <p v-if="nodesByLayer[col.key].length === 0" class="muted" style="font-size: 12.5px">Không có bảng phù hợp</p>
          </div>
        </div>
      </div>
    </template>

    <!-- Clickable Node Detail Inspector -->
    <div v-if="selectedNode" class="card inspector">
      <div class="detail-head">
        <div>
          <h2>{{ selectedNode.label }}</h2>
          <p v-if="selectedNode.path" class="muted">Tệp: <code>{{ selectedNode.path }}</code></p>
        </div>
        <span class="badge badge-accent">{{ selectedNode.layer }}</span>
      </div>

      <div class="grid-2" style="margin-top: 12px">
        <div>
          <h3 class="mini-title">Lấy dữ liệu từ ({{ directUpstream.length }})</h3>
          <div class="pill-wrap">
            <button
              v-for="u in directUpstream"
              :key="u.id"
              type="button"
              class="jump-pill"
              :title="u.keys.join(' | ')"
              @click="selectedId = u.id"
            >
              <span>{{ u.label }}</span>
              <code v-if="u.keys.length > 0" class="key-hint">{{ u.keys[0] }}</code>
            </button>
            <span v-if="directUpstream.length === 0" class="muted">Bảng nguồn gốc</span>
          </div>
        </div>
        <div>
          <h3 class="mini-title">Cung cấp dữ liệu cho ({{ directDownstream.length }})</h3>
          <div class="pill-wrap">
            <button
              v-for="d in directDownstream"
              :key="d.id"
              type="button"
              class="jump-pill downstream"
              :title="d.keys.join(' | ')"
              @click="selectedId = d.id"
            >
              <span>{{ d.label }}</span>
              <code v-if="d.keys.length > 0" class="key-hint">{{ d.keys[0] }}</code>
            </button>
            <span v-if="directDownstream.length === 0" class="muted">Bảng đầu ra cuối (sẵn sàng cho BI)</span>
          </div>
        </div>
      </div>

      <div v-if="selectedNode.columns.length > 0" style="margin-top: 14px">
        <h3 class="mini-title">Cột đầu ra ({{ selectedNode.columns.length }})</h3>
        <div class="pill-wrap">
          <code v-for="c in selectedNode.columns" :key="c" class="col-pill">{{ c }}</code>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
  margin-bottom: 16px;
}
.summary-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 14px;
}
.stat-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 12px 16px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.stat-card strong {
  font-size: 24px;
}
.mode-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}
.mode-tabs {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 4px;
  padding: 4px;
  border-radius: var(--radius);
  border: 1px solid var(--border);
  background: var(--surface);
}
.mode-tab {
  border: none;
  background: transparent;
  color: var(--text-muted);
  padding: 7px 13px;
  border-radius: var(--radius-sm);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.14s ease, color 0.14s ease;
}
.mode-tab:hover {
  color: var(--text);
  background: var(--surface-2);
}
.mode-tab.active {
  background: var(--accent-soft);
  color: var(--accent);
}
.search-input {
  min-width: 240px;
  padding: 7px 11px;
  font-size: 13px;
}
.mermaid-box {
  margin-bottom: 14px;
  padding: 12px 14px;
}
.mermaid-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}
.mermaid-pre {
  max-height: 220px;
  margin: 0;
}
.lineage-board {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
  align-items: start;
}
.lane-head {
  margin-bottom: 12px;
}
.lane-head h2 {
  font-size: 14.5px;
}
.lane-nodes {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.node-card {
  width: 100%;
  text-align: left;
  padding: 10px 12px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  border-left: 4px solid var(--accent);
  background: var(--surface-2);
  color: var(--text);
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 2px;
  transition: opacity 0.15s ease, transform 0.15s ease, border-color 0.15s ease;
}
.node-card strong {
  font-size: 13px;
  word-break: break-word;
}
.node-card.layer-source {
  border-left-color: #64748b;
}
.node-card.layer-staging {
  border-left-color: #2563eb;
}
.node-card.layer-dimension {
  border-left-color: #16a34a;
}
.node-card.layer-fact {
  border-left-color: #d97706;
}
.node-card.selected {
  border-color: var(--accent);
  background: var(--accent-soft);
  transform: translateY(-1px);
}
.node-card.highlighted:not(.selected) {
  border-color: var(--accent);
}
.node-card.dimmed {
  opacity: 0.35;
}
.inspector {
  margin-top: 16px;
}
.detail-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.mini-title {
  font-size: 13px;
  margin-bottom: 6px;
}
.pill-wrap {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.jump-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 9px;
  border-radius: 6px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}
.jump-pill:hover {
  border-color: var(--accent);
}
.jump-pill.downstream {
  border-color: var(--accent);
  background: var(--accent-soft);
  color: var(--accent);
}
.key-hint {
  font-size: 11px;
  font-weight: 500;
  opacity: 0.85;
}
.col-pill {
  font-size: 12px;
  padding: 2px 7px;
  border-radius: 4px;
  background: var(--surface-2);
  border: 1px solid var(--border);
}
@media (max-width: 1020px) {
  .lineage-board {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .summary-strip {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 640px) {
  .lineage-board {
    grid-template-columns: 1fr;
  }
}
</style>
