<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { extractApiError, lineageApi, type LineageGraph, type LineageNode } from '@/api/v2'

const graph = ref<LineageGraph>({
  nodes: [],
  edges: [],
  summary: { source: 0, staging: 0, dimension: 0, fact: 0 },
})
const loading = ref(false)
const errorMsg = ref('')
const selectedId = ref<string | null>(null)

const columnsConfig: Array<{ key: LineageNode['layer']; title: string; subtitle: string }> = [
  { key: 'source', title: '1. Bảng nguồn', subtitle: 'Dữ liệu gốc từ DB' },
  { key: 'staging', title: '2. Staging', subtitle: 'Làm sạch 1-1' },
  { key: 'dimension', title: '3. Dimension', subtitle: 'Bảng danh mục' },
  { key: 'fact', title: '4. Fact', subtitle: 'Bảng giao dịch / chỉ số' },
]

const nodesByLayer = computed(() => {
  const map: Record<LineageNode['layer'], LineageNode[]> = {
    source: [],
    staging: [],
    dimension: [],
    fact: [],
  }
  for (const n of graph.value.nodes) {
    map[n.layer].push(n)
  }
  return map
})

const selectedNode = computed(() => graph.value.nodes.find((n) => n.id === selectedId.value) || null)

const relatedIds = computed(() => {
  const set = new Set<string>()
  if (!selectedId.value) return set
  set.add(selectedId.value)
  // Trace upstream and downstream recursively.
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
    .map((e) => graph.value.nodes.find((n) => n.id === e.from)?.label || e.from)
})

const directDownstream = computed(() => {
  if (!selectedId.value) return []
  return graph.value.edges
    .filter((e) => e.from === selectedId.value)
    .map((e) => graph.value.nodes.find((n) => n.id === e.to)?.label || e.to)
})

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
        <h1>4. Sơ đồ luồng dữ liệu (Lineage)</h1>
        <p class="muted">
          Tự động phân tích từ cú pháp SQL (SQLGlot). Bấm vào bất kỳ bảng nào để làm nổi bật toàn bộ nguồn vào và bảng đích liên quan.
        </p>
      </div>
      <div class="row-actions">
        <button v-if="selectedId" type="button" class="btn btn-sm" @click="selectedId = null">Bỏ chọn</button>
        <button type="button" class="btn btn-sm" :disabled="loading" @click="loadLineage">
          {{ loading ? 'Đang tải...' : '↻ Làm mới sơ đồ' }}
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

    <!-- 4-Column Lineage Board -->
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
            @click="selectedId = selectedId === node.id ? null : node.id"
          >
            <strong>{{ node.label }}</strong>
            <span v-if="node.columns.length > 0" class="muted">{{ node.columns.length }} cột</span>
          </button>
          <p v-if="nodesByLayer[col.key].length === 0" class="muted" style="font-size: 12.5px">Chưa có bảng</p>
        </div>
      </div>
    </div>

    <!-- Node Detail Drawer -->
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
            <span v-for="u in directUpstream" :key="u" class="badge">{{ u }}</span>
            <span v-if="directUpstream.length === 0" class="muted">Bảng nguồn gốc</span>
          </div>
        </div>
        <div>
          <h3 class="mini-title">Cung cấp dữ liệu cho ({{ directDownstream.length }})</h3>
          <div class="pill-wrap">
            <span v-for="d in directDownstream" :key="d" class="badge badge-accent">{{ d }}</span>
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
  margin-bottom: 18px;
}
.summary-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 16px;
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
