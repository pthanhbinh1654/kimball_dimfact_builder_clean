<script setup lang="ts">
import { ref, watch, computed } from 'vue'
import type { JoinCondition, JoinConditionLegacy, JoinSubCondition, JoinSubConditionColumn, JoinSubConditionConstant } from '@/types'
import { useDbStore } from '@/stores/db'
import { bestJoinPairByNames } from '@/utils/factAutoWizard'

type JoinInput = JoinCondition | JoinConditionLegacy | Record<string, unknown>

const props = withDefaults(defineProps<{
  joins: JoinInput[]
  tables: string[]
  context?: 'staging' | 'dimension' | 'fact'
}>(), { context: undefined })

const emit = defineEmits<{
  (e: 'update:joins', value: JoinCondition[]): void
}>()

const db = useDbStore()

const JOIN_TYPES: JoinCondition['join_type'][] = ['LEFT', 'INNER', 'RIGHT']

function normalizeJoinType(raw: string | undefined): JoinCondition['join_type'] {
  const u = String(raw || 'LEFT').toUpperCase().replace(/-/g, ' ')
  if (u === 'FULL OUTER' || u === 'CROSS') return 'LEFT'
  if (u === 'INNER' || u === 'RIGHT' || u === 'LEFT') return u
  return 'LEFT'
}

/** Migrate legacy format (left_column/right_column) to new format (conditions[]) */
function normalizeJoin(j: JoinInput): JoinCondition {
  const jt = normalizeJoinType((j as JoinCondition).join_type)
  const lt = String((j as JoinCondition).left_table || '')
  const rt = String((j as JoinCondition).right_table || '')
  const conds = (j as JoinCondition).conditions
  if (Array.isArray(conds)) {
    return { join_type: jt, left_table: lt, right_table: rt, conditions: [...conds] }
  }
  // Legacy: left_column, right_column
  const lc = String((j as JoinConditionLegacy).left_column || '')
  const rc = String((j as JoinConditionLegacy).right_column || '')
  const conditions: JoinSubCondition[] = []
  if (lc && rc) {
    conditions.push({ type: 'column', left_column: lc, right_column: rc })
  }
  return { join_type: jt, left_table: lt, right_table: rt, conditions }
}

const normalizedJoins = computed<JoinCondition[]>(() => {
  const arr = Array.isArray(props.joins) ? props.joins : []
  return arr.map(j => normalizeJoin(j))
})

// Sync normalized back to parent when we mutate (emit always new format)
function emitJoins(next: JoinCondition[]) {
  emit('update:joins', next)
}

// Cache columns per table
const tableColCache = ref<Record<string, string[]>>({})

async function ensureCols(table: string) {
  if (!table || tableColCache.value[table]) return
  const cols = await db.loadSchema(table, props.context)
  tableColCache.value[table] = cols.map(c => c.name)
}

watch(() => props.tables, (tables) => {
  tables.forEach(t => t && ensureCols(t))
}, { immediate: true })

function addJoin() {
  const firstLeft = props.tables[0] || ''
  const firstRight = props.tables[1] || props.tables[0] || ''
  const next: JoinCondition[] = [...normalizedJoins.value, {
    join_type: 'LEFT',
    left_table: firstLeft,
    right_table: firstRight,
    conditions: [],
  }]
  emitJoins(next)
}

function removeJoin(i: number) {
  const next = normalizedJoins.value.filter((_, idx) => idx !== i)
  emitJoins(next)
}

async function updateJoin(i: number, field: 'join_type' | 'left_table' | 'right_table', value: string) {
  const next = normalizedJoins.value.map((j, idx) =>
    idx === i ? { ...j, [field]: value } : j
  )
  emitJoins(next)
  if (field === 'left_table' || field === 'right_table') {
    const j = next[i]
    if (!j) return
    await Promise.all([ensureCols(j.left_table || ''), ensureCols(j.right_table || '')])
    if (j.left_table && j.right_table) {
      const conds = (j.conditions || []).filter((c): c is JoinSubConditionColumn => c.type === 'column')
      const emptyCol = conds.find(c => !c.left_column || !c.right_column)
      if (emptyCol) {
        const suggested = suggestColumnPair(j.left_table, j.right_table)
        if (suggested) {
          const ci = j.conditions.findIndex(c => c === emptyCol)
          const updated = j.conditions.map((c, idx) =>
            idx === ci && c.type === 'column' ? { ...c, left_column: suggested.left_column, right_column: suggested.right_column } : c
          )
          emitJoins(normalizedJoins.value.map((row, idx) => idx === i ? { ...row, conditions: updated } : row))
        }
      }
    }
  }
}

/** Gợi ý cặp cột join (trùng tên có trọng số; tránh cột mô tả). */
function suggestColumnPair(leftTable: string, rightTable: string): { left_column: string; right_column: string } | null {
  const leftCols = leftTable ? (tableColCache.value[leftTable] || []) : []
  const rightCols = rightTable ? (tableColCache.value[rightTable] || []) : []
  return bestJoinPairByNames(leftCols, rightCols, leftTable, rightTable)
}

async function addCondition(i: number, type: 'column' | 'constant') {
  const j = normalizedJoins.value[i]
  if (!j) return
  let cond: JoinSubCondition
  if (type === 'column') {
    await ensureCols(j.left_table)
    await ensureCols(j.right_table)
    const suggested = suggestColumnPair(j.left_table, j.right_table)
    cond = suggested
      ? { type: 'column', left_column: suggested.left_column, right_column: suggested.right_column }
      : { type: 'column', left_column: '', right_column: '' }
  } else {
    cond = { type: 'constant', table: j.left_table || '', column: '', value: '' }
    if (cond.type === 'constant') await ensureCols(cond.table)
  }
  const next = normalizedJoins.value.map((row, idx) =>
    idx === i ? { ...row, conditions: [...row.conditions, cond] } : row
  )
  emitJoins(next)
}

function removeCondition(joinIdx: number, condIdx: number) {
  const next = normalizedJoins.value.map((row, idx) => {
    if (idx !== joinIdx) return row
    const c = row.conditions.filter((_, i) => i !== condIdx)
    return { ...row, conditions: c }
  })
  emitJoins(next)
}

function updateCondition(joinIdx: number, condIdx: number, updates: Partial<JoinSubConditionColumn> | Partial<JoinSubConditionConstant>) {
  const next = normalizedJoins.value.map((row, idx) => {
    if (idx !== joinIdx) return row
    const c = row.conditions.map((cond, i) =>
      i === condIdx ? { ...cond, ...updates } as JoinSubCondition : cond
    )
    return { ...row, conditions: c }
  })
  emitJoins(next)
  if ('table' in updates && updates.table) ensureCols(updates.table)
}

// One-time migration: khi parent có legacy, emit format mới để lưu đúng
const migrated = ref(false)
function isLegacyJoinRow(x: JoinInput): x is JoinConditionLegacy {
  return typeof x === 'object' && x !== null && ('left_column' in x) && !('conditions' in x)
}
watch(() => props.joins, (raw) => {
  if (migrated.value) return
  const arr = Array.isArray(raw) ? raw : []
  const hasLegacy = arr.some(isLegacyJoinRow)
  if (hasLegacy && arr.length > 0) {
    migrated.value = true
    emitJoins(arr.map((j) => normalizeJoin(j)))
  }
}, { immediate: true })
</script>

<template>
  <div class="join-builder">
    <div class="join-header">
      <span class="join-title">Điều kiện JOIN</span>
      <span class="join-hint">Mỗi dòng = 1 JOIN. Dùng điều kiện con: cột↔cột hoặc cột=const.</span>
      <button class="btn btn-outline btn-xs" @click="addJoin">+ Thêm JOIN</button>
    </div>

    <div v-if="normalizedJoins.length" class="join-head-row">
      <span class="jh jh-type">Loại</span>
      <span class="jh jh-tbl">Bảng trái</span>
      <span class="jh jh-tbl">Bảng phải</span>
      <span class="jh jh-conds">Điều kiện con (AND)</span>
      <span class="jh jh-rm"></span>
    </div>

    <div v-for="(j, i) in normalizedJoins" :key="i" class="join-row-wrap">
      <div class="join-row">
        <select
          class="sel-type"
          :value="j.join_type || 'LEFT'"
          @change="updateJoin(i, 'join_type', ($event.target as HTMLSelectElement).value as JoinCondition['join_type'])"
        >
          <option v-for="t in JOIN_TYPES" :key="t" :value="t">{{ t }}</option>
        </select>

        <select
          class="sel-tbl"
          :value="j.left_table"
          @change="updateJoin(i, 'left_table', ($event.target as HTMLSelectElement).value)"
        >
          <option value="">-- Bảng --</option>
          <option v-for="t in tables" :key="t" :value="t">{{ t }}</option>
        </select>

        <select
          class="sel-tbl"
          :value="j.right_table"
          @change="updateJoin(i, 'right_table', ($event.target as HTMLSelectElement).value)"
        >
          <option value="">-- Bảng --</option>
          <option v-for="t in tables" :key="t" :value="t">{{ t }}</option>
        </select>

        <div class="conds-cell">
          <div v-for="(c, ci) in j.conditions" :key="ci" class="cond-item">
            <template v-if="c.type === 'column'">
              <select
                class="cond-col"
                :value="c.left_column"
                @change="updateCondition(i, ci, { left_column: ($event.target as HTMLSelectElement).value })"
              >
                <option value="">-- Cột trái --</option>
                <option v-for="col in (tableColCache[j.left_table] || [])" :key="col" :value="col">{{ col }}</option>
              </select>
              <span class="cond-eq">=</span>
              <select
                class="cond-col"
                :value="c.right_column"
                @change="updateCondition(i, ci, { right_column: ($event.target as HTMLSelectElement).value })"
              >
                <option value="">-- Cột phải --</option>
                <option v-for="col in (tableColCache[j.right_table] || [])" :key="col" :value="col">{{ col }}</option>
              </select>
            </template>
            <template v-else>
              <select
                class="cond-tbl"
                :value="c.table"
                @change="updateCondition(i, ci, { table: ($event.target as HTMLSelectElement).value })"
              >
                <option value="">-- Bảng --</option>
                <option :value="j.left_table">{{ j.left_table }}</option>
                <option :value="j.right_table">{{ j.right_table }}</option>
              </select>
              <select
                class="cond-col"
                :value="c.column"
                @change="updateCondition(i, ci, { column: ($event.target as HTMLSelectElement).value })"
              >
                <option value="">-- Cột --</option>
                <option v-for="col in (tableColCache[c.table] || [])" :key="col" :value="col">{{ col }}</option>
              </select>
              <span class="cond-eq">=</span>
              <input
                type="text"
                class="cond-value"
                :value="c.value"
                placeholder="Giá trị..."
                @input="updateCondition(i, ci, { value: ($event.target as HTMLInputElement).value })"
              />
            </template>
            <button class="cond-rm" @click="removeCondition(i, ci)" title="Xóa điều kiện">✕</button>
          </div>
          <div class="add-conds">
            <button class="btn btn-outline btn-xs" @click="addCondition(i, 'column')">+ Cột↔Cột</button>
            <button class="btn btn-outline btn-xs" @click="addCondition(i, 'constant')">
              + Cột=Const
            </button>
          </div>
        </div>

        <button class="btn btn-outline btn-xs rm-btn" @click="removeJoin(i)">✕</button>
      </div>
    </div>

    <p v-if="!normalizedJoins.length" class="empty-hint">Chưa có JOIN — thêm nếu dùng nhiều bảng nguồn.</p>
  </div>
</template>

<style scoped>
.join-builder { border: 1px solid var(--c-border); border-radius: var(--radius, 8px); padding: 12px; }
.join-header { display: flex; flex-wrap: wrap; gap: 8px; justify-content: space-between; align-items: center; margin-bottom: 8px; }
.join-title { font-weight: 700; font-size: 12px; text-transform: uppercase; letter-spacing: 0.5px; color: var(--c-text-muted); }
.join-hint { font-size: 11px; color: var(--c-text-muted); flex: 1; min-width: 200px; }
.btn-xs { padding: 2px 8px; font-size: 11px; }

.join-head-row {
  display: grid;
  grid-template-columns: 90px 1fr 1fr 2fr 36px;
  gap: 8px;
  margin-bottom: 6px;
}
.jh { font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: .05em; color: var(--c-text-muted); }
.jh-rm { text-align: center; }

.join-row-wrap { margin-bottom: 10px; }
.join-row {
  display: grid;
  grid-template-columns: 90px 1fr 1fr 2fr 36px;
  gap: 8px;
  align-items: start;
}
.join-row select { font-size: 12px; padding: 5px 6px; border: 1px solid var(--c-border); border-radius: 4px; background: var(--c-bg); }
.sel-type { background: var(--c-bg-alt); font-weight: 600; }
.conds-cell { display: flex; flex-direction: column; gap: 6px; }
.cond-item { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 4px 8px; background: var(--c-bg-alt); border-radius: 4px; }
.cond-col, .cond-tbl { font-size: 11px; padding: 4px 6px; min-width: 80px; }
.cond-value { font-size: 11px; padding: 4px 8px; min-width: 100px; border: 1px solid var(--c-border); border-radius: 4px; }
.cond-eq { font-weight: 700; color: var(--c-text-muted); font-size: 12px; }
.cond-rm { padding: 2px 6px; font-size: 10px; opacity: 0.7; }
.add-conds { display: flex; gap: 6px; flex-wrap: wrap; }
.rm-btn { padding: 3px 6px; font-size: 11px; }
.empty-hint { font-size: 12px; color: var(--c-text-muted); margin: 0; }
</style>
