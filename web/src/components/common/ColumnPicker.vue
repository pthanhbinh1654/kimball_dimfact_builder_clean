<script setup lang="ts">
import { ref, computed } from 'vue'
import type { ColumnInfo } from '@/types'

const props = defineProps<{
  columns: ColumnInfo[]
  selected: string[]
  label?: string
  excludeSelected?: string[]
  lockedSelected?: string[]
}>()

const emit = defineEmits<{
  (e: 'update:selected', value: string[]): void
}>()

const search = ref('')

// Distinct tables present in columns (for multi-table grouping)
const tables = computed(() => {
  const seen = new Set<string>()
  for (const c of props.columns) if (c.table) seen.add(c.table)
  return [...seen]
})

const isMultiTable = computed(() => tables.value.length > 1)

const filtered = computed(() => {
  const exclude = new Set(props.excludeSelected ?? [])
  const base = props.columns.filter(c => !exclude.has(c.name) || props.selected.includes(c.name))
  if (!search.value) return base
  const q = search.value.toLowerCase()
  return base.filter((c) => c.name.toLowerCase().includes(q) || (c.table ?? '').toLowerCase().includes(q))
})

// Group filtered columns by table (for multi-table display)
const grouped = computed(() => {
  if (!isMultiTable.value) return [{ table: null as string | null, cols: filtered.value }]
  const map = new Map<string, ColumnInfo[]>()
  for (const col of filtered.value) {
    const t = col.table ?? '(unknown)'
    if (!map.has(t)) map.set(t, [])
    map.get(t)!.push(col)
  }
  return [...map.entries()].map(([table, cols]) => ({ table, cols }))
})

function toggle(colName: string) {
  const locked = new Set(props.lockedSelected ?? [])
  if (locked.has(colName)) return
  const idx = props.selected.indexOf(colName)
  const next = [...props.selected]
  if (idx >= 0) next.splice(idx, 1)
  else next.push(colName)
  emit('update:selected', next)
}

function selectAll() {
  const locked = new Set(props.lockedSelected ?? [])
  const next = new Set<string>(filtered.value.map((c) => c.name))
  for (const col of locked) next.add(col)
  emit('update:selected', Array.from(next))
}

function selectNone() {
  emit('update:selected', [...new Set(props.lockedSelected ?? [])])
}
</script>

<template>
  <div class="column-picker">
    <div class="picker-header">
      <span class="picker-label">{{ label || 'Columns' }}</span>
      <span class="picker-count">{{ selected.length }}/{{ columns.length }}</span>
    </div>
    <div class="picker-toolbar">
      <input v-model="search" placeholder="Search columns…" class="picker-search" />
      <button class="btn btn-outline btn-xs" @click="selectAll">All</button>
      <button class="btn btn-outline btn-xs" @click="selectNone">None</button>
    </div>
    <ul class="picker-list">
      <template v-for="group in grouped" :key="group.table ?? 'default'">
        <!-- Table group header (only shown in multi-table mode) -->
        <li v-if="isMultiTable && group.table" class="picker-group-header">
          <span class="group-table-name">📋 {{ group.table }}</span>
          <span class="group-count">{{ group.cols.filter(c => selected.includes(c.name)).length }}/{{ group.cols.length }}</span>
        </li>
        <li
          v-for="col in group.cols"
          :key="col.name"
          class="picker-item"
          :class="{ 'picker-item--grouped': isMultiTable, 'picker-item--locked': (lockedSelected || []).includes(col.name) }"
          @click="toggle(col.name)"
        >
          <input
            type="checkbox"
            :checked="selected.includes(col.name)"
            :disabled="(lockedSelected || []).includes(col.name)"
            tabindex="-1"
          />
          <span class="col-name">{{ col.name }}</span>
          <span class="col-type">{{ col.type }}</span>
          <span v-if="col.is_primary || col.is_pk" class="col-pk" title="Primary Key">🔑</span>
          <span v-if="(lockedSelected || []).includes(col.name)" class="col-lock" title="Bắt buộc">🔒</span>
        </li>
      </template>
    </ul>
  </div>
</template>

<style scoped>
.column-picker {
  border: 1px solid var(--c-border);
  border-radius: var(--radius);
  overflow: hidden;
}
.picker-header {
  display: flex;
  justify-content: space-between;
  padding: 8px 12px;
  background: var(--c-bg-sidebar);
  font-size: 12px;
  font-weight: 600;
}
.picker-count {
  color: var(--c-text-muted);
}
.picker-toolbar {
  display: flex;
  gap: 6px;
  padding: 6px 8px;
  border-bottom: 1px solid var(--c-border);
}
.picker-search {
  flex: 1;
  padding: 4px 8px;
  font-size: 12px;
}
.btn-xs {
  padding: 2px 8px;
  font-size: 11px;
}
.picker-list {
  list-style: none;
  max-height: 280px;
  overflow-y: auto;
}
.picker-group-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 5px 12px 4px;
  background: var(--c-bg-alt);
  border-top: 1px solid var(--c-border);
  position: sticky;
  top: 0;
  z-index: 1;
}
.picker-group-header:first-child {
  border-top: none;
}
.group-table-name {
  font-size: 11px;
  font-weight: 700;
  color: var(--c-primary);
  letter-spacing: .04em;
}
.group-count {
  font-size: 10px;
  color: var(--c-text-muted);
}
.picker-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 4px 12px;
  cursor: pointer;
  font-size: 12.5px;
  transition: background 0.1s;
}
.picker-item--grouped {
  padding-left: 20px;
}
.picker-item:hover {
  background: var(--c-bg-sidebar);
}
.picker-item--locked {
  cursor: not-allowed;
  opacity: 0.85;
}
.col-name { flex: 1; }
.col-type {
  font-size: 11px;
  color: var(--c-text-muted);
  font-family: monospace;
}
.col-pk { font-size: 12px; }
.col-lock { font-size: 11px; opacity: 0.8; }
</style>
