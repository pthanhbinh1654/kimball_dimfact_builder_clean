<script setup lang="ts">
defineOptions({ name: 'FactView' })
import { onMounted, ref, watch, computed } from 'vue'
import { useRouter } from 'vue-router'
import { useDbStore } from '@/stores/db'
import { useFactStore } from '@/stores/fact'
import { useConnectionStore } from '@/stores/connection'
import type { ColumnInfo, DerivedMetric, FactAdditionalColumn } from '@/types'
import SqlPreview from '@/components/common/SqlPreview.vue'
import ValidationResults from '@/components/common/ValidationResults.vue'
import JoinBuilder from '@/components/common/JoinBuilder.vue'
import ColumnPicker from '@/components/common/ColumnPicker.vue'
import SchemaSelector from '@/components/common/SchemaSelector.vue'
import HelpTooltip from '@/components/common/HelpTooltip.vue'
import { fetchGrainSuggestions } from '@/api'
import { dbtPersistRun } from '@/utils/dbtPersistRun'
import { isExcludedFromHashDiff } from '@/utils/airbyteStagingDimRules'
import { buildLinearJoinChain } from '@/utils/factAutoWizard'
import { ensureDbtModelPrefix, dbtModelNameFromFirstTable } from '@/utils/modelNaming'
import type { JoinSubConditionColumn } from '@/types'

const router = useRouter()
const db = useDbStore()
const fact = useFactStore()
const conn = useConnectionStore()

const allColumns = ref<ColumnInfo[]>([])
const columnsByTable = ref<Record<string, ColumnInfo[]>>({})
const dbtRunning = ref(false)
const dbtOutput  = ref('')
const dbtSuccess = ref<boolean | null>(null)
const copyMsg    = ref('')

// Schema selector — schema nguồn = đầu vào (staging), schema đích = đầu ra (dim, fact)
const schemaConfig = ref({ source: conn.currentSourceSchema || '', target: conn.currentSchema || '' })

const factModelName = computed(() => ensureDbtModelPrefix('fact_', fact.config.name || ''))

function normalizeFactModelNameOnBlur() {
  const normalized = factModelName.value
  if (normalized && normalized !== fact.config.name) {
    fact.config.name = normalized
  }
}

onMounted(() => {
  db.loadTables('fact')
  if (fact.config.source_tables.length === 0) fact.config.source_tables.push('')
  enforceCurrentStateFactMode()
  const ctxCfg = conn.configByContext?.['fact']
  schemaConfig.value = { source: ctxCfg?.source_schema || conn.currentSourceSchema || '', target: ctxCfg?.schema || conn.currentSchema || '' }
})

function enforceCurrentStateFactMode() {
  // Fact UI chạy cố định theo current_state.
  fact.config.fact_type = 'transaction'
  fact.config.staging_snapshot_pipeline = true
  fact.config.incremental = true
  fact.config.materialization = 'incremental'
  fact.config.incremental_strategy = 'delete+insert'
}

interface GrainSuggestion {
  columns: string[]
  uniqueness_ratio: number
}

const apiGrainSuggestions = ref<{ single: GrainSuggestion[]; composite: GrainSuggestion[]; row_count: number } | null>(null)

// Bước 1 hoàn thành khi có ít nhất 1 bảng
const tablesSelected = computed(() =>
  fact.config.source_tables.some(t => t && t.trim() !== ''),
)

/** Luồng: staging (sau Airbyte) → dim → fact */
const activeSourceTables = computed(() =>
  fact.config.source_tables.map(t => (t ?? '').trim()).filter(Boolean),
)
const hasMultipleSources = computed(() => activeSourceTables.value.length > 1)
const stepJoinNum = computed(() => (hasMultipleSources.value ? 3 : null))
const stepGrainNum = computed(() => (hasMultipleSources.value ? 4 : 3))
const stepMeasuresNum = computed(() => (hasMultipleSources.value ? 5 : 4))

function joinConditionsEffectivelyEmpty(): boolean {
  const j = fact.config.join_conditions || []
  if (!j.length) return true
  return j.every((row) =>
    !(row.conditions || []).some((c) => {
      if (c.type === 'column') {
        const cc = c as JoinSubConditionColumn
        return !!(cc.left_column && cc.right_column)
      }
      // polymorphic: cột=const cần đủ table/column/value
      if (c.type === 'constant') {
        const cc: any = c
        return !!(cc.table && cc.column && String(cc.value ?? '').trim())
      }
      return false
    }),
  )
}

const expectedJoinCount = computed(() => Math.max(0, activeSourceTables.value.length - 1))
const joinsComplete = computed(() => {
  if (!hasMultipleSources.value) return true
  const j = fact.config.join_conditions || []
  if (j.length < expectedJoinCount.value) return false
  return j.slice(0, expectedJoinCount.value).every((row) =>
    (row.conditions || []).some((c) => {
      if (c.type === 'column') {
        const cc = c as JoinSubConditionColumn
        return !!(cc.left_column && cc.right_column)
      }
      if (c.type === 'constant') {
        const cc: any = c
        return !!(cc.table && cc.column && String(cc.value ?? '').trim())
      }
      return false
    }),
  )
})

const modelStepOk = computed(() => !!(fact.config.name || '').trim())

const autoWizardBusy = ref(false)
// Nếu JOIN chưa đủ điều kiện cột↔cột thì mở editor cho người dùng chỉnh.
const showJoinEditor = ref(false)
/** Đổi bảng nguồn → không giữ preview / đo lường / grain / join của lần trước */
const prevFactSourceSig = ref<string | null>(null)
const factSourceLoadSeq = ref(0)

const prevFactSuggestedName = ref('')

function applyFactSuggestedNameFromTable() {
  const first =
    fact.config.source_tables.map((t) => (t ?? '').trim()).filter(Boolean)[0] || ''
  const s = dbtModelNameFromFirstTable('fact_', first)
  fact.config.name = s
  prevFactSuggestedName.value = s
}
watch(
  joinsComplete,
  (ok) => {
    // Mặc định: chưa đủ JOIN thì tự mở editor.
    if (!ok) {
      showJoinEditor.value = true
      return
    }
  },
  { immediate: true },
)

function applyQuickJoins() {
  if (activeSourceTables.value.length < 2) return
  fact.config.join_conditions = buildLinearJoinChain(activeSourceTables.value, columnsByTable.value)
}

function openJoinEditor() {
  showJoinEditor.value = true
}

function collapseJoinEditor() {
  showJoinEditor.value = false
}

function onJoinEditorUpdate(nextJoins: any[]) {
  fact.config.join_conditions = nextJoins
}

function applyQuickGrain() {
  const api = apiGrainSuggestions.value
  let col: string | null = null
  if (api?.single?.[0]?.columns?.[0]) col = api.single[0].columns[0]
  if (!col) {
    const pk = allColumns.value.find((c) => c.is_primary && !isTechnicalGrainColumn(c.name))
    if (pk) col = pk.name
  }
  if (!col) {
    const idish = allColumns.value.find((c) => /id$/i.test(c.name) && !isTechnicalGrainColumn(c.name))
    if (idish) col = idish.name
  }
  if (col && !fact.config.grain_columns.includes(col)) fact.config.grain_columns.push(col)
  if (!fact.config.grain.trim() && col) {
    fact.config.grain = `Mỗi hàng = một bản ghi duy nhất theo cột ${col}`
  }
}

async function applyQuickAll() {
  autoWizardBusy.value = true
  try {
    if (hasMultipleSources.value) applyQuickJoins()
    applyQuickGrain()
    if (!fact.config.is_factless && !(fact.config.measure_columns?.length)) {
      const nums = allColumns.value.filter((c) => /int|numeric|decimal|double|real|float|money|number/i.test(c.type))
      const pick = nums.find(
        (c) => !isTechnicalGrainColumn(c.name) && !/^(.*_)?id$/i.test(c.name) && !/_ab_/i.test(c.name),
      )
      if (pick) fact.config.measure_columns = [pick.name]
    }
  } finally {
    autoWizardBusy.value = false
  }
}

watch(
  () => [conn.connected, activeSourceTables.value[0] ?? ''] as const,
  async ([connected, firstTable]) => {
    apiGrainSuggestions.value = null
    if (!connected || !firstTable) return
    try {
      const { data } = await fetchGrainSuggestions(firstTable, 'fact')
      if (data.success) {
        apiGrainSuggestions.value = {
          single: data.single || [],
          composite: data.composite || [],
          row_count: data.row_count ?? 0,
        }
      }
    } catch {
      apiGrainSuggestions.value = null
    }
  },
  { immediate: true },
)

watch(() => fact.config.source_tables, async (tables) => {
  const loadSeq = ++factSourceLoadSeq.value

  // Chuẩn hóa: một bảng chỉ được chọn tối đa 1 lần (xóa trùng)
  const seenTables = new Set<string>()
  const deduped = tables.map((name) => {
    const n = (name ?? '').trim()
    if (!n) return ''
    if (seenTables.has(n)) return ''
    seenTables.add(n)
    return n
  })
  if (deduped.some((v, idx) => v !== (fact.config.source_tables[idx] ?? ''))) {
    fact.config.source_tables = deduped
  }

  const activeTables = deduped.filter(Boolean)
  const sig = activeTables.join('|')
  const sourceSetChanged = prevFactSourceSig.value !== null && prevFactSourceSig.value !== sig
  if (sourceSetChanged) {
    fact.preview = null
    fact.config.event_date_column = ''
    fact.config.incremental_column = '_loaded_at'
    fact.config.join_conditions = []
    fact.config.join_columns = []
    fact.config.dimension_mappings = []
    fact.config.degenerate_dims = []
    fact.config.additional_columns = []
    showJoinEditor.value = false
  }
  prevFactSourceSig.value = sig

  const firstTableEarly = activeTables[0]
  const suggestedFact = dbtModelNameFromFirstTable('fact_', firstTableEarly || '')
  const curFact = (fact.config.name || '').trim()
  if (!curFact || curFact === prevFactSuggestedName.value) {
    fact.config.name = suggestedFact
  }
  prevFactSuggestedName.value = suggestedFact

  const cols: ColumnInfo[] = []
  const byTable: Record<string, ColumnInfo[]> = {}
  for (const t of activeTables) {
    const tCols = await db.loadSchema(t, 'fact')
    if (loadSeq !== factSourceLoadSeq.value) return
    byTable[t] = tCols
    cols.push(...tCols.map(c => ({ ...c, table: activeTables.length > 1 ? t : undefined })))
  }
  if (loadSeq !== factSourceLoadSeq.value) return

  columnsByTable.value = byTable
  const seen = new Set<string>()
  allColumns.value = cols.filter(c => { if (seen.has(c.name)) return false; seen.add(c.name); return true })
  dbtOutput.value = ''; dbtSuccess.value = null

  if (loadSeq !== factSourceLoadSeq.value) return

  if (sourceSetChanged) {
    const colNameSet = new Set(allColumns.value.map((c) => c.name))
    fact.config.measure_columns = (fact.config.measure_columns || []).filter((m) => colNameSet.has(m))
    fact.config.grain_columns = (fact.config.grain_columns || []).filter((g) => colNameSet.has(g))
    if (fact.config.grain && !colNameSet.has(fact.config.grain)) fact.config.grain = ''
  }

  if (activeTables.length >= 2 && joinConditionsEffectivelyEmpty()) {
    fact.config.join_conditions = buildLinearJoinChain(activeTables, byTable)
  }
  if (activeTables.length < 2) {
    fact.config.join_conditions = []
  }
  if (Array.isArray(fact.config.additional_columns) && fact.config.additional_columns.length) {
    fact.config.additional_columns = fact.config.additional_columns.filter((r) => {
      const tbl = (r.source_table || '').trim()
      const col = (r.source_column || '').trim()
      if (!tbl || !col) return false
      const tCols = byTable[tbl] || []
      return tCols.some((c) => c.name === col)
    })
  }


  if (allColumns.value.length) {
    const typePat = /date|time|stamp/i
    const namePat = /updated|modified|created|loaded|_at$|_dt$/i
    // Auto-detect event_date_column
    if (!fact.config.event_date_column) {
      const dc = allColumns.value.find(c => typePat.test(c.type) || namePat.test(c.name))
      if (dc) fact.config.event_date_column = dc.name
    }
    // Auto-detect incremental_column — prefer loaded_at/updated_at patterns
    if (!fact.config.incremental_column || fact.config.incremental_column === '_loaded_at') {
      const ic = allColumns.value.find(c => /_loaded_at|loaded_at/i.test(c.name))
        ?? allColumns.value.find(c => /updated_at|modified_at/i.test(c.name))
        ?? allColumns.value.find(c => typePat.test(c.type) || namePat.test(c.name))
      if (ic) fact.config.incremental_column = ic.name
    }
  }
}, { deep: true })

// Model name prefix normalization runs on blur & submit (not mid-keystroke) to prevent `fact_fact_*` double-prefixing.

watch(() => db.tables, (tables) => {
  const valid = new Set((tables || []).map((t) => (t ?? '').trim()))
  let changed = false
  const next = fact.config.source_tables.map((t) => {
    const name = (t || '').trim()
    if (!name) return ''
    if (valid.has(name)) return name
    changed = true
    return ''
  })
  if (changed) {
    fact.config.source_tables = next.length ? next : ['']
  }
}, { deep: true })

const additivityOptions = [
  { value: 'additive',     label: 'Additive (cộng được mọi chiều)' },
  { value: 'semi_additive', label: 'Semi-additive (cộng theo một số chiều)' },
  { value: 'non_additive',  label: 'Non-additive (không cộng được)' },
]

const additivityGuide: Record<string, { when: string; formula: string; caution: string }> = {
  additive: {
    when: 'Dùng cho số đo cộng dồn tự nhiên theo mọi chiều (thời gian, chi nhánh, sản phẩm).',
    formula: 'SELECT SUM(<measure>) AS total',
    caution: 'Ví dụ: doanh_thu, so_luong.',
  },
  semi_additive: {
    when: 'Dùng cho số đo chỉ cộng theo một số chiều, thường không cộng dồn theo thời gian.',
    formula: 'EOP = value at MAX(event_date) trong kỳ (không SUM theo ngày)',
    caution: 'Ví dụ: so_du_cuoi_ngay, tồn kho snapshot.',
  },
  non_additive: {
    when: 'Dùng cho tỷ lệ/trung bình/chỉ số đã chuẩn hóa; không cộng trực tiếp.',
    formula: 'ratio = SUM(numerator) / NULLIF(SUM(denominator), 0)',
    caution: 'Không dùng SUM(ty_le) hoặc AVG(avg_da_tong_hop).',
  },
}


function additionalKey(table: string, column: string): string {
  return `${table}::${column}`
}

function parseAdditionalKey(key: string): { table: string; column: string } | null {
  const idx = key.indexOf('::')
  if (idx <= 0) return null
  return {
    table: key.slice(0, idx),
    column: key.slice(idx + 2),
  }
}

const additionalPickerColumns = computed<ColumnInfo[]>(() => {
  const out: ColumnInfo[] = []
  for (const t of activeSourceTables.value) {
    const cols = columnsByTable.value[t] || []
    for (const c of cols) {
      out.push({
        ...c,
        name: additionalKey(t, c.name),
        table: t,
      })
    }
  }
  return out
})

const additionalSelectedKeys = computed(() =>
  (fact.config.additional_columns || [])
    .filter((r) => r.source_table && r.source_column)
    .map((r) => additionalKey(r.source_table, r.source_column)),
)

function setAdditionalSelected(nextKeys: string[]) {
  const prev = fact.config.additional_columns || []
  const aliasByKey = new Map(
    prev
      .filter((r) => r.source_table && r.source_column)
      .map((r) => [additionalKey(r.source_table, r.source_column), r.alias || '']),
  )
  const nextRows: FactAdditionalColumn[] = []
  for (const k of nextKeys) {
    const parsed = parseAdditionalKey(k)
    if (!parsed) continue
    nextRows.push({
      source_table: parsed.table,
      source_column: parsed.column,
      alias: aliasByKey.get(k) || '',
    })
  }
  fact.config.additional_columns = nextRows
}

function removeAdditionalByKey(key: string) {
  setAdditionalSelected(additionalSelectedKeys.value.filter((k) => k !== key))
}

function addSource()           { fact.config.source_tables.push('') }
function removeSource(i: number) { fact.config.source_tables.splice(i, 1) }
// Bảng khả dụng cho từng dòng: loại những bảng đã chọn ở dòng khác (tránh chọn trùng)
function availableTablesForFactRow(index: number) {
  const usedElsewhere = fact.config.source_tables
    .map((t, i) => (i === index ? '' : (t ?? '').trim()))
    .filter(Boolean)
  const usedSet = new Set(usedElsewhere)
  return (db.tables || []).filter((t) => {
    const name = (t ?? '').trim()
    return name && !usedSet.has(name)
  })
}

// Derived metrics
const derivedMetrics = ref<DerivedMetric[]>((fact.config.derived_metrics as DerivedMetric[]) || [])
function addDerivedMetric() { derivedMetrics.value.push({ name: '', expression: '', description: '' }); syncDerivedMetrics() }
function removeDerivedMetric(i: number) { derivedMetrics.value.splice(i, 1); syncDerivedMetrics() }
function syncDerivedMetrics() { fact.config.derived_metrics = derivedMetrics.value.filter(m => m.name && m.expression) }

// Grain inference (§2.2) — detect candidate grain columns
function isTechnicalGrainColumn(name: string): boolean {
  return isExcludedFromHashDiff(name) || /^etl_/i.test(name)
}

const inferredGrainCols = computed(() => {
  if (apiGrainSuggestions.value?.single?.length) {
    const byName = new Map(allColumns.value.map((c) => [c.name, c]))
    return apiGrainSuggestions.value.single
      .map((g) => {
        const colName = g.columns?.[0]
        if (!colName) return null
        const base = byName.get(colName)
        if (!base) return null
        return { ...base, uniqueness_ratio: g.uniqueness_ratio }
      })
      .filter((c): c is ColumnInfo & { uniqueness_ratio: number } => !!c)
      .filter((c) => !fact.config.grain_columns.includes(c.name))
      .filter((c) => !isTechnicalGrainColumn(c.name))
      .slice(0, 6)
  }

  const grainPat = /(^id$|_number$|_no$|^transaction_|_id$|_invoice|_receipt|_reference|^pk_)/i
  return allColumns.value
    .filter(c => !isTechnicalGrainColumn(c.name))
    .filter(c => grainPat.test(c.name) || c.is_primary)
    .filter(c => !fact.config.grain_columns.includes(c.name))
    .slice(0, 5)
})

function applyInferredGrain(col: ColumnInfo) {
  if (!fact.config.grain_columns.includes(col.name))
    fact.config.grain_columns.push(col.name)
}

function applyCompositeGrain(columns: string[]) {
  for (const c of columns) {
    if (!fact.config.grain_columns.includes(c)) {
      fact.config.grain_columns.push(c)
    }
  }
}

// Grain validation
const grainValidation = computed(() => {
  const gc = fact.config.grain_columns
  const g = fact.config.grain
  if (!gc.length && !g) return { status: 'error', msg: 'Chưa định nghĩa grain! Đây là yêu cầu bắt buộc của fact table.' }
  if (!gc.length) return { status: 'warn', msg: 'Đã có mô tả grain nhưng chưa chọn cột grain.' }
  if (!g) return { status: 'warn', msg: 'Nên thêm mô tả grain bằng ngôn ngữ tự nhiên.' }
  return { status: 'ok', msg: `Grain hợp lệ: ${gc.join(', ')}` }
})

const grainStepOk = computed(() => grainValidation.value.status === 'ok')

function additivityFor(col: string): string {
  return fact.config.measure_additivity[col] || 'additive'
}

// Factless: tạm cất measures để bật rồi tắt Factless không làm mất lựa chọn đã chọn
const savedMeasuresBeforeFactless = ref<string[]>([])
const savedAdditivityBeforeFactless = ref<Record<string, string>>({})
watch(() => fact.config.is_factless, (isFactless) => {
  if (isFactless) {
    if (fact.config.measure_columns.length) {
      savedMeasuresBeforeFactless.value = [...fact.config.measure_columns]
      savedAdditivityBeforeFactless.value = { ...(fact.config.measure_additivity ?? {}) }
    }
    fact.config.measure_columns = []
    fact.config.measure_additivity = {}
    fact.config.snapshot_measures = []
    fact.config.derived_metrics = []
  } else if (!fact.config.measure_columns.length && savedMeasuresBeforeFactless.value.length) {
    fact.config.measure_columns = [...savedMeasuresBeforeFactless.value]
    fact.config.measure_additivity = { ...savedAdditivityBeforeFactless.value }
  }
})

// Đồng bộ UI: materialization=incremental <-> incremental checkbox
watch(() => fact.config.materialization, (m) => {
  if (m === 'incremental' && !fact.config.incremental) fact.config.incremental = true
  if ((m === 'table' || m === 'view') && fact.config.incremental) fact.config.incremental = false
})
watch(() => fact.config.incremental, (inc) => {
  if (inc && fact.config.materialization !== 'incremental') fact.config.materialization = 'incremental'
  if (!inc && fact.config.materialization === 'incremental') fact.config.materialization = 'table'
})

async function generate() {
  normalizeFactModelNameOnBlur()
  dbtOutput.value = ''; dbtSuccess.value = null
  await fact.generate()
}

function resetFactUi() {
  prevFactSuggestedName.value = ''
  fact.reset()
  enforceCurrentStateFactMode()
  allColumns.value = []
  columnsByTable.value = {}
  derivedMetrics.value = []
  apiGrainSuggestions.value = null
  dbtOutput.value = ''
  dbtSuccess.value = null
  copyMsg.value = ''
  if (fact.config.source_tables.length === 0) fact.config.source_tables.push('')
}

async function copySql(sql: string) {
  try {
    await navigator.clipboard.writeText(sql)
    copyMsg.value = '✓ Đã copy!'
    setTimeout(() => { copyMsg.value = '' }, 2000)
  } catch { copyMsg.value = '✗ Không copy được' }
}

function downloadSql(sql: string, name: string) {
  const blob = new Blob([sql], { type: 'text/plain' })
  const url  = URL.createObjectURL(blob)
  const a    = document.createElement('a')
  a.href = url; a.download = name; a.click()
  URL.revokeObjectURL(url)
}

const saveLoading = ref(false)
async function saveToProject() {
  if (!factModelName.value) return
  // Regenerate right before save so template fixes (join/hash/etc) are applied.
  await generate()
  if (!fact.preview?.sql) return
  saveLoading.value = true
  try {
    await dbtPersistRun({
      kind: 'fact',
      name: factModelName.value,
      sql:  fact.preview.sql,
      ...(schemaConfig.value.target && { schema: schemaConfig.value.target }),
      ...(schemaConfig.value.source && { source_schema: schemaConfig.value.source }),
    })
    downloadSql(fact.preview.sql, `${fact.config.name || 'fact'}.sql`)
  } catch (e: any) {
    copyMsg.value = '✗ Lưu lỗi: ' + (e.message || '')
    setTimeout(() => { copyMsg.value = '' }, 3000)
  } finally {
    saveLoading.value = false
  }
}

async function runDbt() {
  if (!factModelName.value) return
  // Regenerate right before running dbt so template fixes are applied.
  await generate()
  if (!fact.preview?.sql) return
  dbtRunning.value = true
  dbtOutput.value  = ''; dbtSuccess.value = null
  try {
    const data = await dbtPersistRun({
      kind: 'fact',
      name: factModelName.value,
      sql:  fact.preview.sql,
      ...(schemaConfig.value.target && { schema: schemaConfig.value.target }),
      ...(schemaConfig.value.source && { source_schema: schemaConfig.value.source }),
    })
    dbtSuccess.value = data.success === true
    const batchLine = data.batch_id ? `\n[batch_id: ${data.batch_id}]` : ''
    dbtOutput.value  = [data.stdout, data.stderr].filter(Boolean).join('\n').trim() + batchLine ||
                       (data.success ? `✓ dbt run thành công!${batchLine}` : `✗ dbt run thất bại.${batchLine}`)
  } catch (e: any) {
    dbtSuccess.value = false
    dbtOutput.value  = e.message
  } finally {
    dbtRunning.value = false
  }
}
</script>

<template>
  <div class="fc-view">
    <header class="page-hdr">
      <div>
        <h1>Fact Builder</h1>
        <p>
          Mặc định: <strong>fact snapshot</strong> theo <strong>system-time</strong> —
          đọc qua <code>ref()</code>, incremental <code>delete+insert</code> theo grain, <strong>không</strong> lặp CDC ở fact;
          join dim luôn thêm <code>is_current = true</code> và <code>is_deleted = false</code>.
        </p>
      </div>
    </header>

    <div v-if="!conn.connected" class="alert-warn">
      ⚠️ Chưa kết nối database.
      <button type="button" class="link-btn" @click="router.push('/')">Kết nối ngay →</button>
    </div>

    <SchemaSelector v-model="schemaConfig" context="fact" />

    <section class="card fc-pipeline" aria-label="Luồng dữ liệu">
      <div class="pipeline-track">
        <span class="pipe-node">Airbyte / raw</span>
        <span class="pipe-arrow" aria-hidden="true">→</span>
        <span class="pipe-node pipe-on">Source snapshot <code>stg_*</code>/<code>dim_*</code></span>
        <span class="pipe-arrow" aria-hidden="true">→</span>
        <span class="pipe-node">Dim SCD2 <span class="pipe-hint">(+ <code>is_current</code>, <code>is_deleted=false</code>)</span></span>
        <span class="pipe-arrow" aria-hidden="true">→</span>
        <span class="pipe-node pipe-you">Fact snapshot</span>
      </div>
      <p class="fc-pipeline-note">
        Tư duy system-time: luôn lấy bản ghi hiện hành chưa xóa mềm để tránh nổ join.
      </p>
    </section>

    <!-- Bước 1: nguồn dữ liệu -->
    <section class="card fc-step" aria-labelledby="fc-step-stg">
      <div class="step-header" id="fc-step-stg">
        <span class="step-num">1</span>
        <span>Nguồn dữ liệu (staging/dim)</span>
        <span class="step-note">Ít nhất 1 bảng</span>
        <span v-if="tablesSelected" class="step-done" title="Đã chọn bảng">✓</span>
      </div>
      <div v-if="hasMultipleSources" class="multi-table-banner">
        <strong>Đa bảng nguồn</strong>
        <span v-for="(t, i) in activeSourceTables" :key="i" class="table-chip">{{ t }}</span>
        <span class="muted">— JOIN ở bước {{ stepJoinNum }}</span>
      </div>
      <div class="source-list">
        <div v-for="(_, i) in fact.config.source_tables" :key="i" class="source-row">
          <span v-if="fact.config.source_tables.length > 1" class="row-label">#{{ i + 1 }}</span>
          <select v-model="fact.config.source_tables[i]" class="source-select">
            <option value="">-- Chọn bảng --</option>
            <option v-for="t in availableTablesForFactRow(i)" :key="t" :value="t">{{ t }}</option>
          </select>
          <button
            v-if="fact.config.source_tables.length > 1"
            type="button"
            class="btn btn-outline btn-sm icon-only"
            title="Xóa dòng"
            @click="removeSource(i)"
          >
            ✕
          </button>
        </div>
      </div>
      <button type="button" class="btn btn-outline btn-sm mt8" @click="addSource">+ Thêm bảng nguồn</button>
    </section>

    <!-- Bước 2+: Chỉ hiện sau khi chọn bảng -->
    <template v-if="tablesSelected">

      <section class="card fc-quick mt12" aria-label="Gợi ý nhanh">
        <div class="fc-quick-row">
          <div class="fc-quick-text">
            <strong class="fc-quick-title">Gợi ý nhanh</strong>
            <p class="fc-quick-desc">
              Tự động: đa bảng sẽ <strong>điền JOIN</strong> theo thứ tự bảng (cột trùng tên / khóa). Bấm
              <strong>Tất cả</strong> để áp JOIN + grain (DB hoặc PK), và một measure số nếu thiếu.
            </p>
          </div>
          <div class="fc-quick-btns">
            <button
              v-if="hasMultipleSources"
              type="button"
              class="btn btn-outline btn-sm"
              title="Tạo lại JOIN T0→T1→T2 theo cột khớp"
              @click="applyQuickJoins"
            >
              Áp JOIN
            </button>
            <button type="button" class="btn btn-outline btn-sm" @click="applyQuickGrain">Áp Grain</button>
            <button type="button" class="btn btn-primary btn-sm" :disabled="autoWizardBusy" @click="applyQuickAll">
              Tất cả
            </button>
          </div>
        </div>
        <p v-if="hasMultipleSources && !joinsComplete" class="fc-quick-warn">
          JOIN chưa đủ điều kiện — thử <button type="button" class="link-inline" @click="applyQuickJoins">Áp JOIN</button> sau khi sắp xếp đúng thứ tự bảng ở bước 1.
        </p>
      </section>

      <!-- Bước 2: model fact + đọc source -->
      <section class="card fc-step mt12" aria-labelledby="fc-step-model">
        <div class="step-header" id="fc-step-model">
          <span class="step-num">2</span>
          <span>Model fact &amp; đọc source</span>
          <span v-if="modelStepOk" class="step-done" title="Đã đặt tên model">✓</span>
        </div>
        <div class="model-grid">
          <div class="form-group span-2">
            <label for="fact-model-name">
              Tên model dbt
              <HelpTooltip
                text="Tên file models/facts/<tên>.sql = tên model dbt; tên bảng trong DB mặc định trùng tên (trừ khi có alias trong SQL). Tiền tố fact_. Có thể sửa tay; đổi bảng nguồn sẽ tự cập nhật nếu chưa tách khỏi gợi ý."
              />
            </label>
            <div class="model-name-row">
              <input
                id="fact-model-name"
                name="fact_model_name"
                v-model="fact.config.name"
                class="full-width model-name-editable"
                placeholder="fact_..."
                autocomplete="off"
                spellcheck="false"
                @blur="normalizeFactModelNameOnBlur"
              />
              <button type="button" class="btn btn-outline btn-sm" @click="applyFactSuggestedNameFromTable">
                Cập nhật theo bảng đầu
              </button>
            </div>
          </div>
          <div class="form-group">
            <label>Loại fact</label>
            <input value="Current state (fixed)" class="full-width" readonly />
          </div>
          <div class="form-group">
            <label>Materialization</label>
            <input value="Incremental (delete+insert theo grain)" class="full-width" readonly />
          </div>
        </div>
        <div class="fc-callout fc-callout-pipeline">
          <strong>Current state (fixed)</strong> — đọc <code>stg_*</code>/<code>dim_*</code> qua <code>ref()</code>,
          incremental <code>delete+insert</code> theo grain, join dim luôn <code>is_current = true</code> và <code>is_deleted = false</code>.
        </div>
        <details class="fc-adv mt8">
          <summary>Tùy chọn</summary>
          <div class="form-row checkbox-row checkbox-row-fact">
          <label class="checkbox-label chk-rich">
            <input type="checkbox" v-model="fact.config.is_late_arriving" />
            <span class="chk-title">Late-arriving <span class="chk-sub">(dim đến sau)</span></span>
            <HelpTooltip
              text="Thường KHÔNG cần khi pipeline luôn chạy tuần tự staging → dim → fact và dim luôn đầy đủ trước fact. Chỉ bật khi có khả năng fact đến trước dim (late-arriving), để gắn cờ _is_late_arriving phục vụ lọc/reprocess."
            />
          </label>
          <label class="checkbox-label chk-rich">
            <input type="checkbox" v-model="fact.config.hash_diff" />
            <span class="chk-title">Hash diff <span class="chk-sub">(dấu vân tay hàng)</span></span>
            <HelpTooltip
              text="Mục đích: tạo giá trị băm (hash) trên tổ hợp các cột nghiệp vụ (grain, measure, degenerate…) để biết một hàng fact có đổi nội dung hay không dù grain không đổi — hữu ích audit và một số kịch bản incremental. Trên giao diện có mục mô tả SQL khi bật; generator có thể bổ sung chi tiết theo phiên bản."
            />
          </label>
          </div>
        </details>
        <div class="fc-subsection mt12">
          <h3 class="fc-subtitle">Incremental snapshot</h3>
          <p class="field-hint fc-snapshot-inc-body">
            SQL sinh ra: <code>incremental_strategy='delete+insert'</code>, <code>unique_key</code> = các cột grain đã chọn.
            Nguồn là model <code>stg_*</code> qua <code>ref()</code>.
          </p>
        </div>
      </section>

      <!-- Bước 3: JOIN nhiều source -->
      <section v-if="hasMultipleSources" class="card fc-step mt12" :aria-label="'Bước ' + stepJoinNum + ' JOIN'">
        <div class="step-header">
          <span class="step-num">{{ stepJoinNum }}</span>
          <span>JOIN giữa các bảng nguồn</span>
          <span class="badge-req">Bắt buộc</span>
          <span v-if="joinsComplete" class="step-done" title="JOIN đủ điều kiện">✓</span>
        </div>
        <div v-if="showJoinEditor">
          <div class="join-editor-actions">
            <button type="button" class="btn btn-outline btn-sm" @click="collapseJoinEditor">
              Thu gọn
            </button>
          </div>
          <JoinBuilder
            :joins="fact.config.join_conditions"
            :tables="activeSourceTables"
            context="fact"
            @update:joins="onJoinEditorUpdate"
          />
        </div>
        <div v-else class="fc-callout">
          <strong>{{ joinsComplete ? 'JOIN đã đủ điều kiện.' : 'JOIN chưa đủ điều kiện — cần thiết lập ít nhất 1 cặp cột nối.' }}</strong>
          <p class="hint-text" style="margin-top:6px">
            {{ joinsComplete ? 'Muốn chỉnh tay (vd. đổi cột join), bấm nút dưới.' : 'Mở trình chỉnh JOIN hoặc dùng nút Áp JOIN ở phần Gợi ý nhanh.' }}
          </p>
          <button type="button" class="btn btn-outline btn-sm" @click="openJoinEditor">
            Chỉnh tay JOIN
          </button>
        </div>
      </section>

      <!-- Grain -->
      <div class="card fc-step mt12">
        <div class="step-header">
          <span class="step-num">{{ stepGrainNum }}</span>
          Grain &amp; thời điểm hệ thống
          <HelpTooltip text="Một hàng fact = một grain. Join dim mặc định theo system-time (is_current + is_deleted=false)." />
          <span v-if="grainStepOk" class="step-done" title="Grain hợp lệ">✓</span>
        </div>
        <!-- Grain validation banner -->
        <div :class="['grain-validation', grainValidation.status]">
          <span v-if="grainValidation.status === 'ok'">✅</span>
          <span v-else-if="grainValidation.status === 'warn'">⚠️</span>
          <span v-else>❌</span>
          {{ grainValidation.msg }}
        </div>
        <div class="form-group mt8">
          <label>Mô tả grain</label>
          <input v-model="fact.config.grain" placeholder="Mỗi hàng là 1 đơn hàng trong 1 ngày" />
        </div>
        <div class="form-group mt8">
          <label>Cột xác định grain</label>
          <div class="tag-input">
            <span v-for="(g, i) in fact.config.grain_columns" :key="i" class="tag">
              {{ g }} <button type="button" class="tag-remove" @click="fact.config.grain_columns.splice(i, 1)">×</button>
            </span>
            <select @change="(e: Event) => { const v = (e.target as HTMLSelectElement).value; if (v && !fact.config.grain_columns.includes(v)) fact.config.grain_columns.push(v); (e.target as HTMLSelectElement).value = '' }">
              <option value="">+ Thêm cột grain</option>
              <option v-for="col in allColumns" :key="col.name" :value="col.name">{{ col.name }}</option>
            </select>
          </div>
          <!-- Grain inference suggestions (§2.2) -->
          <div v-if="inferredGrainCols.length" class="grain-inference mt6">
            <span class="grain-infer-label">💡 Gợi ý:</span>
            <button
              type="button"
              v-for="col in inferredGrainCols" :key="col.name"
              class="grain-infer-chip"
              @click="applyInferredGrain(col)"
            >
              {{ col.name }}{{ col.is_primary ? ' 🔑' : '' }}
              <span v-if="(col as any).uniqueness_ratio !== undefined" class="grain-ratio">
                {{ Math.round((col as any).uniqueness_ratio * 10000) / 100 }}%
              </span>
            </button>
          </div>
          <div v-if="apiGrainSuggestions?.composite?.length" class="grain-inference mt6">
            <span class="grain-infer-label">🧩 Composite:</span>
            <button
              type="button"
              v-for="combo in apiGrainSuggestions.composite"
              :key="combo.columns.join('|')"
              class="grain-infer-chip composite"
              @click="applyCompositeGrain(combo.columns)"
            >
              {{ combo.columns.join(' + ') }}
              <span class="grain-ratio">{{ Math.round(combo.uniqueness_ratio * 10000) / 100 }}%</span>
            </button>
          </div>
        </div>
      </div>

      <!-- Measures -->
      <div v-if="!fact.config.is_factless" class="card fc-step mt12">
        <div class="step-header-row">
          <div class="step-header" style="margin-bottom:0">
            <span class="step-num">{{ stepMeasuresNum }}</span> Thước đo (measures)
          </div>
          <label class="checkbox-label chk-rich factless-inline">
            <input type="checkbox" v-model="fact.config.is_factless" />
            <span class="chk-title">Factless</span>
            <HelpTooltip text="Fact không có measure số: chỉ grain + chiều dimension (vd. sự kiện chỉ đếm sự tồn tại, hoặc bridge)." />
          </label>
        </div>
        <ColumnPicker
          :columns="allColumns.filter(c => /int|numeric|decimal|double|real|float|money|number/i.test(c.type))"
          :selected="fact.config.measure_columns"
          label="Chọn cột measure (số liệu đo lường)"
          @update:selected="fact.config.measure_columns = $event"
        />
        <p v-if="!fact.config.is_factless && !(fact.config.measure_columns?.length)" class="hint-warn mt8">
          Chưa chọn measure — fact thường cần ít nhất một cột số (trừ khi bật Factless).
        </p>
        <div v-if="fact.config.measure_columns.length" class="additivity-table mt8">
          <div class="add-header">Tính cộng được (Additivity)</div>

          <div v-for="m in fact.config.measure_columns" :key="m" class="add-row">
            <span class="add-col-name">{{ m }}</span>
            <div class="add-col-detail">
              <select
                :value="additivityFor(m)"
                @change="(e: Event) => fact.config.measure_additivity[m] = (e.target as HTMLSelectElement).value"
              >
                <option v-for="a in additivityOptions" :key="a.value" :value="a.value">{{ a.label }}</option>
              </select>
              <div class="add-formula">
                <code>{{ additivityGuide[additivityFor(m)]?.formula }}</code>
                <span>{{ additivityGuide[additivityFor(m)]?.when }}</span>
                <span class="add-caution">{{ additivityGuide[additivityFor(m)]?.caution }}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
      <div v-else class="card fc-step mt12">
        <div class="step-header-row">
          <div class="step-header" style="margin-bottom:0">
            <span class="step-num">{{ stepMeasuresNum }}</span> Thước đo (measures)
          </div>
          <label class="checkbox-label chk-rich factless-inline">
            <input type="checkbox" v-model="fact.config.is_factless" />
            <span class="chk-title">Factless</span>
            <HelpTooltip text="Fact không có measure số: chỉ grain + chiều dimension (vd. sự kiện chỉ đếm sự tồn tại, hoặc bridge)." />
          </label>
        </div>
        <p class="hint-text mt8">Đang ở chế độ Factless: bỏ qua chọn measures, chỉ dùng grain + dimension.</p>
      </div>

      <!-- Hash Diff -->
      <div v-if="fact.config.hash_diff" class="card fc-step mt12">
        <div class="step-header">Hash diff — ghi chú</div>
        <p class="hint-text">
          Bạn đã bật <strong>Hash diff</strong>: mục tiêu là có một cột băm phản ánh nội dung nghiệp vụ của hàng fact (thường gồm grain + measure + degenerate dimension) để phát hiện &quot;cùng grain nhưng đổi số liệu/mô tả&quot;.
          Khác với <strong>Factless</strong> (không measure). Chi tiết cột trong SQL phụ thuộc phiên bản generator; xem khối SQL đã sinh bên dưới sau khi bấm Sinh SQL.
        </p>
      </div>

      <div class="card fc-step mt12">
        <div class="step-header-row">
          <div class="step-header" style="margin-bottom:0">
            Cột bổ sung đưa vào fact
            <HelpTooltip text="Chọn thêm cột không phải measure (ví dụ text/ngày/trạng thái). Có thể lấy từ nhiều bảng sau khi JOIN." />
            <span class="optional-badge">Tuỳ chọn</span>
          </div>
        </div>
        <ColumnPicker
          :columns="additionalPickerColumns"
          :selected="additionalSelectedKeys"
          label="Chọn cột bổ sung (không phải measure)"
          @update:selected="setAdditionalSelected"
        />
        <div v-if="(fact.config.additional_columns || []).length" class="derived-table mt8">
          <div class="derived-header"><span>Bảng nguồn</span><span>Cột nguồn</span><span>Alias output (tuỳ chọn)</span><span></span></div>
          <div
            v-for="row in (fact.config.additional_columns || [])"
            :key="additionalKey(row.source_table, row.source_column)"
            class="derived-row"
          >
            <input :value="row.source_table" readonly />
            <input :value="row.source_column" readonly />
            <input v-model="row.alias" :placeholder="row.source_column" />
            <button type="button" class="btn-icon" @click="removeAdditionalByKey(additionalKey(row.source_table, row.source_column))">🗑</button>
          </div>
        </div>
        <p v-else class="empty-hint mt8">Tuỳ chọn: thêm cột mô tả/ngày/trạng thái để giữ thêm ngữ cảnh trong fact.</p>
      </div>

      <!-- Derived Metrics -->
      <div class="card fc-step mt12">
        <div class="step-header-row">
          <div class="step-header" style="margin-bottom:0">
            Derived metrics
            <HelpTooltip text="Chỉ số tính từ measures bằng biểu thức SQL (vd: revenue / quantity)." />
            <span class="optional-badge">Tuỳ chọn</span>
          </div>
          <button type="button" class="btn btn-outline btn-sm" @click="addDerivedMetric">+ Thêm</button>
        </div>
        <div v-if="derivedMetrics.length" class="derived-table mt8">
          <div class="derived-header"><span>Tên Metric</span><span>Biểu Thức SQL</span><span>Mô tả</span><span></span></div>
          <div v-for="(m, i) in derivedMetrics" :key="i" class="derived-row">
            <input v-model="m.name" placeholder="revenue_per_unit" @blur="syncDerivedMetrics" />
            <input v-model="m.expression" placeholder="total_revenue / NULLIF(quantity, 0)" @blur="syncDerivedMetrics" />
            <input v-model="m.description" placeholder="Doanh thu / đơn vị" @blur="syncDerivedMetrics" />
            <button type="button" class="btn-icon" @click="removeDerivedMetric(i)">🗑</button>
          </div>
        </div>
        <p v-else class="empty-hint">Tuỳ chọn: thêm chỉ số tính toán như tỷ lệ, trung bình, hiệu...</p>
      </div>

      <div class="actions-row mt12">
        <button type="button" class="btn btn-primary" :disabled="!fact.config.name || fact.loading" @click="generate">
          {{ fact.loading ? 'Đang sinh SQL…' : '⚡ Sinh SQL' }}
        </button>
        <button type="button" class="btn btn-outline" @click="resetFactUi">Làm lại</button>
      </div>

      <p v-if="fact.error" class="error-text">⚠️ {{ fact.error }}</p>

      <!-- Kết quả -->
      <template v-if="fact.preview">
        <ValidationResults :items="fact.preview.validation" />

        <div class="result-header mt12">
          <h3 class="result-title">SQL đã sinh</h3>
          <div class="result-actions">
            <button type="button" class="btn-icon" @click="copySql(fact.preview.sql)">📋 Copy</button>
            <span v-if="copyMsg" class="copy-msg">{{ copyMsg }}</span>
            <button type="button" class="btn-icon" :disabled="saveLoading" @click="saveToProject" title="Tải về">⬇ Tải về</button>
            <button type="button" class="btn btn-primary btn-sm" :disabled="dbtRunning" @click="runDbt">
              {{ dbtRunning ? '⏳ dbt…' : '🚀 Chạy dbt' }}
            </button>
          </div>
        </div>

        <div v-if="dbtOutput" class="dbt-output" :class="dbtSuccess ? 'dbt-ok' : 'dbt-err'">
          <div class="dbt-output-header">
            <strong>{{ dbtSuccess ? '✅ dbt thành công' : '❌ dbt lỗi' }}</strong>
          </div>
          <pre class="dbt-log">{{ dbtOutput }}</pre>
        </div>

        <SqlPreview title="SQL Fact">
          <pre class="code-block">{{ fact.preview.sql }}</pre>
        </SqlPreview>
      </template>

    </template>

    <div v-if="!tablesSelected" class="placeholder-hint">
      <span class="ph-icon">📥</span>
      <p>Chọn bảng <code>stg_*</code> ở bước 1 (sau Airbyte/raw) để cấu hình fact.</p>
    </div>

  </div>
</template>

<style scoped>
.fc-view {
  padding: 24px;
  width: 100%;
}
.page-hdr {
  border-bottom: 3px solid var(--c-primary);
  padding-bottom: 0.75em;
  margin-bottom: 1.25em;
}
.page-hdr h1 {
  font-size: 1.45em;
  margin-bottom: 0.15em;
  color: var(--c-text-bold);
}
.page-hdr p {
  color: var(--c-text-muted);
  font-size: 0.82em;
  margin: 0;
}
.card {
  background: var(--c-bg, #fff);
  border: 1px solid var(--c-border);
  border-radius: 10px;
  padding: 16px 18px;
}
.fc-quick {
  background: linear-gradient(135deg, rgba(var(--c-primary-rgb, 70, 130, 240), 0.06), var(--c-bg, #fff));
  border-color: rgba(var(--c-primary-rgb, 70, 130, 240), 0.25);
}
.fc-quick-row {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  gap: 12px 16px;
  justify-content: space-between;
}
.fc-quick-text { flex: 1; min-width: 220px; }
.fc-quick-title { display: block; font-size: 0.88em; margin-bottom: 6px; color: var(--c-text-bold); }
.fc-quick-desc {
  margin: 0;
  font-size: 0.78em;
  color: var(--c-text-muted);
  line-height: 1.45;
}
.fc-quick-btns {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.fc-quick-warn {
  margin: 10px 0 0;
  font-size: 0.78em;
  color: #e65100;
  padding: 8px 10px;
  background: #fff8e1;
  border-radius: 6px;
  border: 1px solid #ffe082;
}
.link-inline {
  background: none;
  border: none;
  padding: 0;
  color: var(--c-primary);
  text-decoration: underline;
  cursor: pointer;
  font: inherit;
}
.step-done {
  margin-left: auto;
  font-size: 0.85em;
  color: var(--c-success, #2e7d32);
  font-weight: 700;
}
.fc-pipeline {
  margin-bottom: 12px;
}
.fc-pipeline-note {
  margin: 10px 0 0;
  font-size: 0.78em;
  line-height: 1.45;
  color: var(--c-text-muted);
}
.pipe-hint {
  font-weight: 400;
  opacity: 0.9;
}
.fc-callout-pipeline {
  background: rgba(46, 125, 50, 0.06);
  border-color: rgba(46, 125, 50, 0.22);
}
.fc-pipeline-toggle {
  margin: 0;
  align-items: flex-start;
}
.fc-pipeline-hint {
  margin: 10px 0 0;
  padding-top: 8px;
  border-top: 1px dashed var(--c-border);
  font-size: 0.8em;
  line-height: 1.45;
  color: var(--c-text-muted);
  margin-bottom: 0;
}
.fc-pipeline-hint-warn {
  color: var(--c-danger, #c62828);
}
.fc-snapshot-inc-body {
  margin: 0;
  line-height: 1.5;
}
.pipeline-track {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
  font-size: 0.8em;
}
.pipe-node {
  padding: 4px 10px;
  border-radius: 999px;
  background: var(--c-bg-alt);
  border: 1px solid var(--c-border);
  color: var(--c-text-muted);
}
.pipe-node code {
  font-size: 0.9em;
}
.pipe-on {
  border-color: var(--c-primary);
  color: var(--c-primary);
  font-weight: 600;
}
.pipe-you {
  background: rgba(var(--c-primary-rgb, 70, 130, 240), 0.08);
  border-color: var(--c-primary);
  color: var(--c-text-bold);
}
.pipe-arrow {
  color: var(--c-text-muted);
  font-weight: 700;
}
.fc-step .step-header {
  font-size: 0.68em;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.12em;
  color: var(--c-text-muted);
  margin-bottom: 14px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.step-header-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 0.9em;
  flex-wrap: wrap;
  gap: 8px;
}
.step-num {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  background: var(--c-primary);
  color: #fff;
  border-radius: 50%;
  font-size: 0.75em;
  flex-shrink: 0;
}
.step-note {
  font-size: 0.9em;
  font-weight: 500;
  text-transform: none;
  letter-spacing: 0;
  color: var(--c-text-muted);
  font-style: italic;
}
.badge-req {
  font-size: 0.65em;
  font-weight: 600;
  background: rgba(245, 106, 106, 0.12);
  color: var(--c-danger);
  border-radius: 6px;
  padding: 2px 8px;
  text-transform: uppercase;
  letter-spacing: 0.04em;
}
.source-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.source-row {
  display: flex;
  align-items: center;
  gap: 8px;
}
.row-label {
  font-size: 0.72em;
  font-weight: 700;
  color: var(--c-primary);
  min-width: 28px;
}
.source-select {
  flex: 1;
  min-width: 0;
  padding: 8px 10px;
  border: 1px solid var(--c-border);
  border-radius: 8px;
  background: var(--c-bg);
  color: var(--c-text-bold);
  font-size: 0.88em;
}
.icon-only {
  min-width: 36px;
  padding-left: 0;
  padding-right: 0;
}
.model-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px 16px;
  align-items: end;
}
@media (max-width: 560px) {
  .model-grid {
    grid-template-columns: 1fr;
  }
}
.model-grid .span-2 {
  grid-column: span 2;
}
@media (max-width: 560px) {
  .model-grid .span-2 {
    grid-column: span 1;
  }
}
.full-width {
  width: 100%;
}
.muted {
  color: var(--c-text-muted);
}
.normal-case {
  text-transform: none;
  letter-spacing: 0;
  font-weight: 400;
}
.fc-callout {
  margin-top: 12px;
  padding: 10px 12px;
  font-size: 0.8em;
  line-height: 1.45;
  background: rgba(var(--c-primary-rgb, 70, 130, 240), 0.06);
  border: 1px solid rgba(var(--c-primary-rgb, 70, 130, 240), 0.2);
  border-radius: 8px;
  color: var(--c-text-bold);
}
.fc-subsection {
  padding-top: 12px;
  border-top: 1px dashed var(--c-border);
}
.fc-subtitle {
  margin: 0 0 10px 0;
  font-size: 0.72em;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--c-text-muted);
}
.fc-adv {
  border: 1px dashed rgba(var(--c-primary-rgb, 70, 130, 240), 0.35);
  border-radius: 10px;
  padding: 10px 12px;
  background: rgba(var(--c-primary-rgb, 70, 130, 240), 0.04);
}
.fc-adv summary {
  cursor: pointer;
  font-weight: 800;
  font-size: 0.78em;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--c-text-muted);
  user-select: none;
}
.fc-adv summary::-webkit-details-marker {
  display: none;
}
.checkbox-row {
  flex-wrap: wrap;
  gap: 12px 20px;
}
.checkbox-row-fact {
  align-items: flex-start;
}
.chk-rich {
  display: inline-flex;
  align-items: flex-start;
  gap: 6px 8px;
  max-width: min(100%, 320px);
  line-height: 1.35;
}
.chk-rich input[type='checkbox'] {
  margin-top: 3px;
  flex-shrink: 0;
}
.chk-rich .chk-title {
  font-weight: 600;
  font-size: 0.88em;
  display: inline;
}
.factless-inline {
  margin-left: auto;
  max-width: none;
  align-items: center;
}
.factless-inline .chk-title {
  font-size: 0.84em;
}
.chk-sub {
  font-weight: 400;
  color: var(--c-text-muted);
  font-size: 0.92em;
}
.locked-row {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px 14px;
  padding: 8px 10px;
  background: var(--c-bg-alt, #f4f6f8);
  border-radius: 8px;
  border-left: 3px solid var(--c-primary);
  font-size: 0.82em;
}
.span-all {
  grid-column: 1 / -1;
}
.locked-label {
  font-weight: 700;
  color: var(--c-text-muted);
  text-transform: uppercase;
  font-size: 0.72em;
  letter-spacing: 0.06em;
  min-width: 100px;
}
.locked-value {
  color: var(--c-text-bold);
  flex: 1;
}
.tag-add-select {
  padding: 6px 10px;
  border: 1px solid var(--c-border);
  border-radius: 8px;
  background: var(--c-bg);
  font-size: 0.85em;
}
.alert-warn {
  display: flex;
  align-items: center;
  gap: 10px;
  background: rgba(245, 106, 106, 0.07);
  border: 1px solid rgba(245, 106, 106, 0.25);
  border-radius: 8px;
  padding: 10px 14px;
  font-size: 0.85em;
  color: var(--c-danger);
  margin-bottom: 1em;
}
.link-btn {
  background: none;
  border: none;
  color: var(--c-primary);
  font-weight: 600;
  cursor: pointer;
  font-size: 1em;
}
.mt8 {
  margin-top: 8px;
}
.mt12 {
  margin-top: 12px;
}
.form-row {
  display: flex;
  gap: 16px;
  align-items: flex-end;
  flex-wrap: wrap;
}
.model-name-synced {
  background: var(--c-bg-alt, #f4f4f5);
  cursor: default;
}
.model-name-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.model-name-row .model-name-editable {
  flex: 1;
  min-width: 140px;
}
.form-group {
  display: flex;
  flex-direction: column;
}
.form-group label {
  font-size: 0.72em;
  font-weight: 600;
  color: var(--c-text-bold);
  margin-bottom: 0.25em;
  text-transform: uppercase;
  letter-spacing: 0.05em;
}
.form-group input,
.form-group select {
  padding: 8px 10px;
  border: 1px solid var(--c-border);
  border-radius: 8px;
  background: var(--c-bg);
  color: var(--c-text-bold);
  font-size: 0.88em;
}
.field-hint {
  font-size: 0.72em;
  color: var(--c-text-muted);
  margin-top: 4px;
  font-style: italic;
}
.checkbox-label {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 0.85em;
  cursor: pointer;
}
.multi-table-banner {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  background: rgba(var(--c-primary-rgb, 70, 130, 240), 0.06);
  border: 1px solid rgba(var(--c-primary-rgb, 70, 130, 240), 0.2);
  border-radius: 8px;
  font-size: 0.8em;
  margin-bottom: 12px;
}
.table-chip {
  padding: 2px 10px;
  background: var(--c-primary);
  color: #fff;
  border-radius: 999px;
  font-size: 0.75em;
  font-weight: 600;
}
.tag-input { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.tag { display: inline-flex; align-items: center; gap: 4px; padding: 2px 8px; background: var(--c-bg-alt); border: 1px solid var(--c-border); border-radius: 12px; font-size: .78em; }
.tag-remove { background: none; border: none; color: var(--c-text-muted); font-size: .9em; line-height: 1; padding: 0; cursor: pointer; }
.additivity-table { border: 1px solid var(--c-border); border-radius: 6px; overflow: hidden; }
.add-header { background: var(--c-bg-alt); padding: 6px 10px; font-size: .72em; font-weight: 700; text-transform: uppercase; letter-spacing: .08em; color: var(--c-text-muted); }
.add-row { display: flex; align-items: flex-start; gap: 12px; padding: 6px 10px; border-top: 1px solid var(--c-border); }
.add-col-name { min-width: 140px; font-size: .83em; font-weight: 600; color: var(--c-text-bold); }
.add-row select { padding: 4px 8px; border: 1px solid var(--c-border); border-radius: 4px; font-size: .82em; background: var(--c-bg); }
.add-col-detail { display: flex; flex-direction: column; gap: 6px; flex: 1; min-width: 0; }
.add-formula { display: flex; flex-direction: column; gap: 3px; font-size: .77em; color: var(--c-text-muted); }
.add-formula code { width: fit-content; max-width: 100%; overflow-x: auto; background: var(--c-bg-alt); border: 1px solid var(--c-border); border-radius: 4px; padding: 2px 6px; color: var(--c-text-bold); }
.add-caution { color: #8a6d3b; }
.empty-hint { font-size: .82em; color: var(--c-text-muted); margin: 0; }
.actions-row { display: flex; gap: 8px; align-items: center; }
.error-text { color: var(--c-danger); margin-top: 10px; font-size: .85em; }
.result-header { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; margin-bottom: 8px; }
.result-title { font-size: .9em; font-weight: 600; color: var(--c-success); margin: 0; }
.result-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.btn-icon { background: var(--c-bg-alt); border: 1px solid var(--c-border); border-radius: 6px; padding: 5px 10px; font-size: .8em; cursor: pointer; color: var(--c-text-bold); transition: border-color .15s; }
.btn-icon:hover { border-color: var(--c-primary); }
.copy-msg { font-size: .78em; color: var(--c-success); }
.btn-sm { padding: 6px 14px; font-size: .82em; }
.code-block {
  margin: 0;
  padding: 14px;
  font-size: 0.78em;
  line-height: 1.45;
  overflow-x: auto;
  background: #1a1d23;
  color: #d4d4d4;
  max-height: 420px;
  overflow-y: auto;
}
.dbt-output { margin-top: 12px; border-radius: 6px; overflow: hidden; }
.dbt-output-header { padding: 8px 12px; font-size: .8em; }
.dbt-ok .dbt-output-header { background: rgba(73,191,157,.1); color: var(--c-success); }
.dbt-err .dbt-output-header { background: rgba(245,106,106,.1); color: var(--c-danger); }
.dbt-log { background: #1a1d23; color: #d4d4d4; padding: 12px 14px; font-size: .78em; line-height: 1.5; white-space: pre-wrap; word-break: break-all; max-height: 320px; overflow-y: auto; margin: 0; }
.hint-warn { font-size: .82em; color: #e65100; margin: 0; padding: 8px 10px; background: #fff8e1; border: 1px solid #ffe082; border-radius: 6px; }
.placeholder-hint {
  text-align: center;
  padding: 2.5em 1em;
  color: var(--c-text-muted);
  border: 1px dashed var(--c-border);
  border-radius: 10px;
  margin-top: 12px;
}
.ph-icon {
  font-size: 2em;
  display: block;
  margin-bottom: 0.35em;
}
.placeholder-hint p {
  font-size: 0.9em;
  margin: 0;
}
/* Grain validation */
.grain-validation { padding: 6px 12px; border-radius: 6px; font-size: .82em; margin-bottom: 4px; }
.grain-validation.ok { background: var(--c-info-bg); color: var(--c-info); border: 1px solid var(--c-info-border); }
.grain-validation.warn { background: var(--c-badge-warning-bg); color: var(--c-badge-warning-text); border: 1px solid var(--c-warning); }
.grain-validation.error { background: rgba(231, 76, 60, 0.14); color: var(--c-danger); border: 1px solid var(--c-danger); }
.hint-text { color: var(--c-text-muted, #888); font-size: .8em; margin: 0 0 8px; }
/* Derived metrics */
.derived-table { border: 1px solid var(--c-border); border-radius: 6px; overflow: hidden; }
.derived-header { display: grid; grid-template-columns: 1fr 2fr 1.5fr 32px; gap: 8px; padding: 6px 10px; background: var(--c-bg-alt); font-size: .72em; font-weight: 700; text-transform: uppercase; letter-spacing: .08em; color: var(--c-text-muted); }
.derived-row { display: grid; grid-template-columns: 1fr 2fr 1.5fr 32px; gap: 8px; padding: 6px 10px; border-top: 1px solid var(--c-border); align-items: center; }
.derived-row input { background: var(--c-bg); border: 1px solid var(--c-border); border-radius: 4px; padding: 4px 8px; font-size: .85em; color: var(--c-text); font-family: monospace; width: 100%; }
.optional-badge { font-size: .7em; background: #e3f2fd; color: #1565c0; border-radius: 10px; padding: 1px 7px; font-weight: 500; }
/* Grain inference (§2.2) */
.grain-inference { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
.grain-infer-label { font-size: .78em; color: var(--c-text-muted); font-style: italic; }
.grain-infer-chip { background: var(--c-badge-info-bg); border: 1px solid var(--c-border-solid); color: var(--c-badge-info-text); border-radius: 12px; padding: 2px 10px; font-size: .75em; cursor: pointer; font-weight: 500; font-family: monospace; }
.grain-infer-chip:hover { border-color: var(--c-primary); }
.grain-infer-chip.composite { background: var(--c-info-bg); border-color: var(--c-info-border); color: var(--c-info); }
.grain-ratio { font-size: .68em; margin-left: 6px; opacity: .8; }

.join-editor-actions {
  display: flex;
  justify-content: flex-end;
  margin-bottom: 8px;
}
</style>

