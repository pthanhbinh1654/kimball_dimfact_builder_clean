<script setup lang="ts">
import { computed } from 'vue'
import type { LineageEdge, LineageNode } from '@/api/v2'

const props = defineProps<{
  nodes: LineageNode[]
  edges: LineageEdge[]
  selectedId: string | null
}>()

const emit = defineEmits<{
  select: [id: string]
}>()

const facts = computed(() =>
  props.nodes.filter((n) => n.layer === 'fact').sort((a, b) => a.label.localeCompare(b.label)),
)
const dims = computed(() =>
  props.nodes.filter((n) => n.layer === 'dimension').sort((a, b) => a.label.localeCompare(b.label)),
)

const linkLookup = computed(() => {
  const map = new Map<string, string[]>()
  for (const e of props.edges) {
    const k = `${e.from}|${e.to}`
    const prev = map.get(k) || []
    map.set(k, [...prev, ...(e.keys || [])])
  }
  return map
})

function cellInfo(dimId: string, factId: string): { linked: boolean; keys: string[] } {
  const k = `${dimId}|${factId}`
  if (!linkLookup.value.has(k)) return { linked: false, keys: [] }
  return { linked: true, keys: linkLookup.value.get(k) || [] }
}

function dimUsageCount(dimId: string): number {
  return facts.value.filter((f) => cellInfo(dimId, f.id).linked).length
}

function factDimCount(factId: string): number {
  return dims.value.filter((d) => cellInfo(d.id, factId).linked).length
}
</script>

<template>
  <div class="bus-shell card">
    <div class="bus-head">
      <div>
        <h2>Ma trận Bus Kimball (Fact × Dimension)</h2>
        <p class="muted">
          Nhìn nhanh các <strong>Conformed Dimension</strong> dùng chung giữa nhiều Fact (VD: <code>dim_org_branches</code>, <code>dim_customers</code>). Bấm vào tên bảng hoặc ô nối để xem chi tiết.
        </p>
      </div>
      <span class="badge badge-accent">{{ facts.length }} Fact × {{ dims.length }} Dimension</span>
    </div>

    <p v-if="facts.length === 0 || dims.length === 0" class="muted">
      Cần có ít nhất 1 bảng Dimension và 1 bảng Fact để hiển thị Ma trận Bus Kimball.
    </p>

    <div v-else class="table-scroll">
      <table class="bus-table">
        <thead>
          <tr>
            <th scope="col" class="sticky-col">Bảng Fact \ Dimension</th>
            <th v-for="d in dims" :key="d.id" scope="col">
              <button
                type="button"
                class="th-btn"
                :class="{ active: selectedId === d.id }"
                @click="emit('select', d.id)"
              >
                {{ d.label }}
              </button>
            </th>
            <th scope="col" class="num-col">Số Dim</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="f in facts" :key="f.id" :class="{ rowActive: selectedId === f.id }">
            <th scope="row" class="sticky-col">
              <button
                type="button"
                class="row-btn"
                :class="{ active: selectedId === f.id }"
                @click="emit('select', f.id)"
              >
                {{ f.label }}
              </button>
            </th>
            <td v-for="d in dims" :key="`${f.id}-${d.id}`" class="cell-center">
              <button
                v-if="cellInfo(d.id, f.id).linked"
                type="button"
                class="hit-pill"
                :title="cellInfo(d.id, f.id).keys.join(' | ') || `${f.label} ↔ ${d.label}`"
                @click="emit('select', f.id)"
              >
                ✓
                <span v-if="cellInfo(d.id, f.id).keys.length > 1" class="multi-cnt">
                  ×{{ cellInfo(d.id, f.id).keys.length }}
                </span>
              </button>
              <span v-else class="empty-dot">·</span>
            </td>
            <td class="num-col"><strong>{{ factDimCount(f.id) }}</strong></td>
          </tr>
        </tbody>
        <tfoot>
          <tr>
            <th scope="row" class="sticky-col muted">Mức dùng chung (Conformed)</th>
            <td v-for="d in dims" :key="`sum-${d.id}`" class="cell-center">
              <span class="badge" :class="{ 'badge-success': dimUsageCount(d.id) >= 2 }">
                {{ dimUsageCount(d.id) }}/{{ facts.length }}
              </span>
            </td>
            <td class="num-col">—</td>
          </tr>
        </tfoot>
      </table>
    </div>
  </div>
</template>

<style scoped>
.bus-shell {
  padding: 16px;
}
.bus-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}
.bus-head h2 {
  font-size: 16px;
  margin-bottom: 3px;
}
.table-scroll {
  overflow-x: auto;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
}
.bus-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.bus-table th,
.bus-table td {
  padding: 9px 10px;
  border-bottom: 1px solid var(--border);
  border-right: 1px solid var(--border);
  white-space: nowrap;
}
.bus-table thead th {
  background: var(--surface-2);
  font-weight: 700;
}
.bus-table tfoot th,
.bus-table tfoot td {
  background: var(--surface-2);
  border-bottom: none;
}
.sticky-col {
  text-align: left;
  position: sticky;
  left: 0;
  background: var(--surface);
  z-index: 1;
}
.bus-table thead .sticky-col,
.bus-table tfoot .sticky-col {
  background: var(--surface-2);
}
.rowActive td,
.rowActive .sticky-col {
  background: var(--accent-soft);
}
.th-btn,
.row-btn {
  border: none;
  background: transparent;
  color: var(--text);
  font-weight: 700;
  font-size: 12.5px;
  cursor: pointer;
  padding: 2px 4px;
  border-radius: 4px;
}
.th-btn:hover,
.row-btn:hover,
.th-btn.active,
.row-btn.active {
  color: var(--accent);
  text-decoration: underline;
}
.cell-center,
.num-col {
  text-align: center;
}
.hit-pill {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid var(--success);
  background: var(--success-soft);
  color: var(--success);
  font-weight: 700;
  font-size: 12px;
  cursor: pointer;
}
.multi-cnt {
  font-size: 10.5px;
}
.empty-dot {
  color: var(--text-muted);
  opacity: 0.45;
}
</style>
