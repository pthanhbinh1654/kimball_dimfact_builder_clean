<script setup lang="ts">
import { computed } from 'vue'
import { Handle, Position, type Node, type NodeProps } from '@xyflow/vue'
import type { LineageNode } from '@/api/v2'

export type TableNodeData = {
  lineage: LineageNode
  expanded: boolean
  isSelected: boolean
  isHighlighted: boolean
  isDimmed: boolean
  activeCols: string[]
  onToggleExpand: (id: string) => void
  onFocusNode: (id: string) => void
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
</script>

<template>
  <div
    class="db-node"
    :class="{
      selected: data.isSelected,
      highlighted: data.isHighlighted && !data.isSelected,
      dimmed: data.isDimmed,
      expanded: data.expanded,
    }"
    :style="{ '--layer-accent': meta.color }"
    @dblclick.stop="data.onFocusNode(data.lineage.id)"
  >
    <Handle type="target" :position="Position.Left" class="db-handle" />
    <Handle type="source" :position="Position.Right" class="db-handle" />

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

    <div v-if="data.expanded && classifiedCols.length > 0" class="db-cols">
      <div
        v-for="c in classifiedCols"
        :key="c.name"
        class="db-col-row"
        :class="{ activeCol: c.active }"
      >
        <span class="col-badge" :class="`b-${c.tag.toLowerCase()}`">{{ c.tag }}</span>
        <span class="col-name" :title="c.name">{{ c.name }}</span>
      </div>
    </div>
    <div v-else-if="!data.expanded" class="db-compact-sub">
      <span>{{ data.lineage.columns.length > 0 ? `${data.lineage.columns.length} cột · Kéo để sắp xếp` : 'Bảng nguồn DB' }}</span>
    </div>
  </div>
</template>

<style scoped>
.db-node {
  width: 248px;
  border-radius: 10px;
  border: 1.5px solid var(--border);
  background: var(--surface);
  color: var(--text);
  box-shadow: 0 3px 10px rgba(0, 0, 0, 0.08);
  transition: box-shadow 0.15s ease, border-color 0.15s ease, opacity 0.15s ease;
  overflow: hidden;
  font-family: inherit;
}
.db-node:hover {
  border-color: var(--layer-accent);
  box-shadow: 0 6px 18px rgba(0, 0, 0, 0.14);
}
.db-node.highlighted {
  border-color: var(--accent);
  box-shadow: 0 0 0 2px var(--accent-soft), 0 6px 18px rgba(37, 99, 235, 0.16);
}
.db-node.selected {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px var(--accent-soft), 0 10px 24px rgba(37, 99, 235, 0.24);
}
.db-node.dimmed {
  opacity: 0.24;
}
.db-head {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 8px 10px;
  background: var(--surface-2);
  border-top: 4px solid var(--layer-accent);
  border-bottom: 1px solid var(--border);
}
.layer-chip {
  flex-shrink: 0;
  font-size: 10px;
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
  padding: 2px 6px;
  border-radius: 5px;
  cursor: pointer;
}
.exp-btn:hover {
  border-color: var(--accent);
  color: var(--accent);
}
.db-compact-sub {
  padding: 6px 10px;
  font-size: 11px;
  color: var(--text-muted);
}
.db-cols {
  display: flex;
  flex-direction: column;
  max-height: 240px;
  overflow-y: auto;
  padding: 4px 0;
}
.db-col-row {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 3px 10px;
  font-size: 11.5px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
.db-col-row:hover {
  background: var(--surface-2);
}
.db-col-row.activeCol {
  background: var(--accent-soft);
  font-weight: 700;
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
.db-handle {
  width: 9px !important;
  height: 9px !important;
  border: 2px solid var(--surface) !important;
  background: var(--layer-accent) !important;
}
</style>
