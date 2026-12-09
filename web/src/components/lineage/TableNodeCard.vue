<script setup lang="ts">
import { computed } from 'vue'
import { Handle, Position, type Node, type NodeProps } from '@xyflow/vue'
import type { LineageNode } from '@/api/v2'

export type RelationRole = 'none' | 'self' | 'upstream' | 'downstream'

export type TableNodeData = {
  lineage: LineageNode
  expanded: boolean
  direction: 'LR' | 'TB'
  relationRole: RelationRole
  isDimmed: boolean
  inCount: number
  outCount: number
  activeCols: string[]
  onToggleExpand: (id: string) => void
  onFocusNode: (id: string) => void
  onHoverNode: (id: string | null) => void
}

export type TableFlowNode = Node<TableNodeData, 'dbtable'>

const props = defineProps<NodeProps<TableFlowNode>>()

interface ColItem {
  name: string
  tag: 'SK' | 'PK' | 'FK' | 'DATE' | 'NUM' | 'COL'
  active: boolean
}

const layerMeta: Record<LineageNode['layer'], { label: string; color: string }> = {
  source: { label: 'SRC', color: '#64748b' },
  staging: { label: 'STG', color: '#2563eb' },
  dimension: { label: 'DIM', color: '#16a34a' },
  fact: { label: 'FACT', color: '#d97706' },
}

const meta = computed(() => layerMeta[props.data.lineage.layer])
const targetPos = computed(() => (props.data.direction === 'TB' ? Position.Top : Position.Left))
const sourcePos = computed(() => (props.data.direction === 'TB' ? Position.Bottom : Position.Right))

const classifiedCols = computed<ColItem[]>(() => {
  const node = props.data.lineage
  const activeSet = new Set((props.data.activeCols || []).map((c) => c.toLowerCase()))
  return node.columns.map((c, idx) => {
    const low = c.toLowerCase()
    let tag: ColItem['tag'] = 'COL'
    if (low.endsWith('_sk')) tag = 'SK'
    else if (idx === 0 || (node.layer === 'dimension' && idx === 1)) tag = 'PK'
    else if (low.endsWith('_id') || low.endsWith('_code') || low.endsWith('_pk')) tag = 'FK'
    else if (low.endsWith('_date') || low.endsWith('_at') || low.endsWith('_ts')) tag = 'DATE'
    else if (/(amount|price|qty|quantity|total|cost|fee|discount|revenue|count|duration|balance|limit|hours|weight|rate)/i.test(low)) {
      tag = 'NUM'
    }
    return { name: c, tag, active: activeSet.has(low) }
  })
})

const visibleCols = computed(() => classifiedCols.value.slice(0, 7))
const hiddenCount = computed(() => Math.max(0, classifiedCols.value.length - visibleCols.value.length))
</script>

<template>
  <div
    class="db-node"
    :class="[
      `role-${data.relationRole}`,
      { dimmed: data.isDimmed, expanded: data.expanded },
    ]"
    :style="{ '--layer-accent': meta.color }"
    @mouseenter="data.onHoverNode(data.lineage.id)"
    @mouseleave="data.onHoverNode(null)"
    @dblclick.stop="data.onFocusNode(data.lineage.id)"
  >
    <!-- Role Floating Ribbon for Instant Input vs Output Clarity -->
    <div v-if="data.relationRole === 'upstream'" class="role-ribbon up">⬅ NGUỒN VÀO (INPUT)</div>
    <div v-else-if="data.relationRole === 'downstream'" class="role-ribbon down">ĐẦU RA (OUTPUT) ➡</div>
    <div v-else-if="data.relationRole === 'self'" class="role-ribbon self">★ ĐANG XEM</div>

    <Handle type="target" :position="targetPos" class="db-handle in-handle" title="Cổng đầu vào (Input)" />
    <Handle type="source" :position="sourcePos" class="db-handle out-handle" title="Cổng đầu ra (Output)" />

    <div class="db-head">
      <span class="layer-chip">{{ meta.label }}</span>
      <strong class="db-title" :title="data.lineage.label">{{ data.lineage.label }}</strong>
      <button
        v-if="data.lineage.columns.length > 0"
        type="button"
        class="exp-btn nodrag nopan"
        :title="data.expanded ? 'Thu gọn cột' : `Xem ${data.lineage.columns.length} cột`"
        @click.stop="data.onToggleExpand(data.lineage.id)"
      >
        {{ data.expanded ? '▾' : '▸' }} {{ data.lineage.columns.length }}
      </button>
    </div>

    <div v-if="data.expanded && visibleCols.length > 0" class="db-cols">
      <div
        v-for="c in visibleCols"
        :key="c.name"
        class="db-col-row"
        :class="{ activeCol: c.active }"
      >
        <span class="col-badge" :class="`b-${c.tag.toLowerCase()}`">{{ c.tag }}</span>
        <span class="col-name" :title="c.name">{{ c.name }}</span>
      </div>
      <div v-if="hiddenCount > 0" class="db-more">+ {{ hiddenCount }} cột khác (bấm xem ở khung chi tiết)</div>
    </div>

    <div class="db-foot">
      <span class="io-stat" :class="{ has: data.inCount > 0 }" title="Số bảng cung cấp dữ liệu vào bảng này">
        ← {{ data.inCount }} vào
      </span>
      <span class="io-stat" :class="{ has: data.outCount > 0 }" title="Số bảng nhận dữ liệu từ bảng này">
        {{ data.outCount }} ra →
      </span>
    </div>
  </div>
</template>

<style scoped>
.db-node {
  position: relative;
  width: 256px;
  border-radius: 10px;
  border: 1.5px solid var(--border);
  background: var(--surface);
  color: var(--text);
  box-shadow: 0 3px 10px rgba(0, 0, 0, 0.08);
  transition: box-shadow 0.14s ease, border-color 0.14s ease, opacity 0.14s ease;
  font-family: inherit;
}
.db-node:hover {
  border-color: var(--layer-accent);
  box-shadow: 0 8px 20px rgba(0, 0, 0, 0.15);
}
.db-node.role-self {
  border-color: #2563eb;
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.25), 0 10px 26px rgba(37, 99, 235, 0.24);
}
.db-node.role-upstream {
  border-color: #059669;
  box-shadow: 0 0 0 2.5px rgba(5, 150, 105, 0.22), 0 8px 20px rgba(5, 150, 105, 0.18);
}
.db-node.role-downstream {
  border-color: #d97706;
  box-shadow: 0 0 0 2.5px rgba(217, 119, 6, 0.22), 0 8px 20px rgba(217, 119, 6, 0.18);
}
.db-node.dimmed {
  opacity: 0.22;
}
.role-ribbon {
  position: absolute;
  top: -20px;
  left: 8px;
  font-size: 9.5px;
  font-weight: 800;
  letter-spacing: 0.04em;
  padding: 2px 8px;
  border-radius: 999px;
  color: #ffffff;
  white-space: nowrap;
  pointer-events: none;
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.16);
}
.role-ribbon.up {
  background: #059669;
}
.role-ribbon.down {
  background: #d97706;
}
.role-ribbon.self {
  background: #2563eb;
}
.db-head {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 7px 10px;
  background: var(--surface-2);
  border-top: 4px solid var(--layer-accent);
  border-bottom: 1px solid var(--border);
  border-radius: 8px 8px 0 0;
}
.layer-chip {
  flex-shrink: 0;
  font-size: 9.5px;
  font-weight: 800;
  letter-spacing: 0.04em;
  padding: 2px 6px;
  border-radius: 4px;
  background: var(--layer-accent);
  color: #ffffff;
}
.db-title {
  flex: 1;
  min-width: 0;
  font-size: 12.5px;
  font-weight: 700;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.exp-btn {
  flex-shrink: 0;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: 5px;
  cursor: pointer;
}
.exp-btn:hover {
  border-color: var(--accent);
  color: var(--accent);
}
.db-cols {
  display: flex;
  flex-direction: column;
  padding: 4px 0;
}
.db-col-row {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 2.5px 10px;
  font-size: 11.5px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
.db-col-row.activeCol {
  background: var(--accent-soft);
  font-weight: 700;
}
.db-more {
  padding: 2px 10px 4px;
  font-size: 10.5px;
  color: var(--text-muted);
  font-style: italic;
}
.col-badge {
  flex-shrink: 0;
  width: 32px;
  text-align: center;
  font-size: 9px;
  font-weight: 800;
  padding: 1px 3px;
  border-radius: 3px;
  background: var(--surface-2);
  color: var(--text-muted);
  font-family: system-ui, sans-serif;
}
.col-badge.b-sk {
  background: var(--accent-soft);
  color: var(--accent);
}
.col-badge.b-pk {
  background: var(--success-soft);
  color: var(--success);
}
.col-badge.b-fk {
  background: rgba(37, 99, 235, 0.14);
  color: #2563eb;
}
.col-badge.b-num {
  background: var(--warning-soft);
  color: var(--warning);
}
.col-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.db-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 10px;
  border-top: 1px solid var(--border);
  background: var(--surface-2);
  border-radius: 0 0 8px 8px;
  font-size: 10.5px;
  color: var(--text-muted);
}
.io-stat.has {
  color: var(--text);
  font-weight: 600;
}
.db-handle {
  width: 10px !important;
  height: 10px !important;
  border: 2px solid var(--surface) !important;
}
.in-handle {
  background: #059669 !important;
}
.out-handle {
  background: #d97706 !important;
}
</style>
