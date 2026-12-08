<script setup lang="ts">
defineOptions({ name: 'StagingView' })
import { onMounted, ref, watch, computed } from 'vue'
import { useRouter } from 'vue-router'
import { useDbStore } from '@/stores/db'
import { useStagingStore } from '@/stores/staging'
import { useConnectionStore } from '@/stores/connection'
import type { ColumnInfo, DataQualityRule, StagingConfig, StagingPreview } from '@/types'
import { fetchTablePK, fetchTableFK, fetchSystemColumns } from '@/api'
import { dbtPersistRun, type DbtPersistRunOptions } from '@/utils/dbtPersistRun'
import SqlPreview from '@/components/common/SqlPreview.vue'
import SchemaSelector from '@/components/common/SchemaSelector.vue'
import HelpTooltip from '@/components/common/HelpTooltip.vue'
import axios from 'axios'

const router = useRouter()
const db = useDbStore()
const staging = useStagingStore()
const conn = useConnectionStore()

interface ColRow extends ColumnInfo {
  selected: boolean
  rename: string
  cast: string        // Type cast, e.g. "INTEGER", "DATE"  
  transform_expr: string  // Expression override, e.g. "UPPER(name)"
  isSystem: boolean
  tableName: string
}

const columns = ref<ColRow[]>([])
const showSystem = ref(false)
const showAdvancedCols = ref(false)   // toggle for cast/expression columns
const selectedTables = ref<string[]>([])
const selectedTablesLoadSeq = ref(0)

// Danh sách bảng đã chọn (duy nhất) – dùng cho hiển thị banner, tính toán khác
const normalizedSelectedTables = computed(() => {
  const seen = new Set<string>()
  const result: string[] = []
  for (const raw of selectedTables.value) {
    const name = (raw ?? '').trim()
    if (!name || seen.has(name)) continue
    seen.add(name)
    result.push(name)
  }
  return result
})

// Các bảng khả dụng cho 1 dòng dropdown – loại bỏ những bảng đã chọn ở dòng khác
function availableTablesForRow(index: number) {
  const usedElsewhere = new Set(
    selectedTables.value
      .map((t, i) => (i === index ? '' : (t ?? '').trim()))
      .filter(Boolean),
  )
  return (db.tables || []).filter((t) => {
    const name = (t ?? '').trim()
    if (!name) return false
    return !usedElsewhere.has(name)
  })
}

const primaryTable = computed(() => normalizedSelectedTables.value[0] ?? '')
// Đồng bộ hành vi "Loại bỏ cột hệ thống tự động" với UI:
// - Khi bật: luôn hiển thị cột hệ thống + mặc định bỏ chọn các cột system.
watch(
  () => staging.config.exclude_system_cols,
  (val) => {
    if (val) {
      showSystem.value = true
      columns.value = columns.value.map((c) =>
        c.isSystem ? { ...c, selected: false } : c,
      )
    }
  },
)


// ── Data Quality Rules ────────────────────────────────────────────────────
const dataQualityRules = ref<DataQualityRule[]>([])
const qualityTestOptions = [
  { value: 'not_null',        label: 'Not Null' },
  { value: 'unique',          label: 'Unique' },
  { value: 'accepted_values', label: 'Accepted Values' },
  { value: 'expression',      label: 'Custom Expression' },
  { value: 'range',           label: 'Value Range' },
  { value: 'relationships',   label: 'Relationship (FK)' },
]

function addQualityRule() {
  dataQualityRules.value.push({ column: '', test: 'not_null' })
}
function removeQualityRule(i: number) {
  dataQualityRules.value.splice(i, 1)
}

// (Removed) Source Freshness feature

// ── Data Preview (§4.2) ──────────────────────────────────────────────────
interface SampleData {
  columns: string[]
  rows: (string | number | null)[][]
  filtered_count?: number
  returned?: number
  limit?: number
  offset?: number
  total_columns?: number
}
const sampleDataByTable = ref<Record<string, SampleData>>({})
const sampleLoading = ref(false)
const showPreview = ref(false)
const previewSearch = ref('')
const previewFilterCol = ref('')
const previewFilterVal = ref('')
const previewSortCol = ref('')
const previewSortDir = ref<'asc' | 'desc'>('asc')
const previewRandom = ref(false)
const previewLimit = ref(20)
const previewOffset = ref(0)
const previewSelectedColumns = ref<string[]>([])

const previewAvailableColumns = computed(() => {
  const firstTable = primaryTable.value
  if (!firstTable) return []
  const names = columns.value
    .filter((c) => c.tableName === firstTable)
    .map((c) => c.name)
  return Array.from(new Set(names))
})

const sampleEntries = computed(() => {
  const entries: Array<{ table: string; data: SampleData }> = []
  for (const table of normalizedSelectedTables.value) {
    const data = sampleDataByTable.value[table]
    if (data) entries.push({ table, data })
  }
  return entries
})

const primarySampleData = computed(() => sampleDataByTable.value[primaryTable.value] ?? null)

const canPreviewPrev = computed(() => previewOffset.value > 0)
const canPreviewNext = computed(() => {
  const data = primarySampleData.value
  if (!data) return false
  const returned = data.returned ?? data.rows.length
  const total = data.filtered_count ?? 0
  return (previewOffset.value + returned) < total
})

function togglePreviewColumn(col: string) {
  if (previewSelectedColumns.value.includes(col)) {
    previewSelectedColumns.value = previewSelectedColumns.value.filter((c) => c !== col)
  } else {
    previewSelectedColumns.value = [...previewSelectedColumns.value, col]
  }
}

function resetPreviewFilters() {
  previewSearch.value = ''
  previewFilterCol.value = ''
  previewFilterVal.value = ''
  previewSortCol.value = ''
  previewSortDir.value = 'asc'
  previewRandom.value = false
  previewOffset.value = 0
  loadPreview()
}

function applyPreviewFilters() {
  previewOffset.value = 0
  loadPreview()
}

function nextPreviewPage() {
  if (!canPreviewNext.value) return
  previewOffset.value += previewLimit.value
  loadPreview()
}

function prevPreviewPage() {
  if (!canPreviewPrev.value) return
  previewOffset.value = Math.max(0, previewOffset.value - previewLimit.value)
  loadPreview()
}

async function loadPreview() {
  const tables = normalizedSelectedTables.value
  if (!tables.length) return
  sampleLoading.value = true
  try {
    const params: Record<string, string | number> = {
      limit: previewLimit.value,
      offset: previewOffset.value,
    }
    if (previewSearch.value.trim()) params.search = previewSearch.value.trim()
    if (previewFilterCol.value && previewFilterVal.value.trim()) {
      params.filter_col = previewFilterCol.value
      params.filter_val = previewFilterVal.value.trim()
    }
    if (previewSortCol.value) {
      params.sort_col = previewSortCol.value
      params.sort_dir = previewSortDir.value
    }
    if (previewRandom.value) params.sample = 'random'
    if (previewSelectedColumns.value.length) {
      params.columns = previewSelectedColumns.value.join(',')
    }
    if (schemaConfig.value.source) params.schema = schemaConfig.value.source

    const settled = await Promise.allSettled(
      tables.map(async (table) => {
        const res = await axios.get(`/api/tables/${table}/sample`, { params })
        return { table, data: res.data as SampleData }
      }),
    )

    const next: Record<string, SampleData> = {}
    for (const item of settled) {
      if (item.status === 'fulfilled') {
        next[item.value.table] = item.value.data
      }
    }

    sampleDataByTable.value = next
    showPreview.value = Object.keys(next).length > 0
  } catch {
    sampleDataByTable.value = {}
    showPreview.value = false
  }
  finally { sampleLoading.value = false }
}

// ── Data Profiling (§3.2) ────────────────────────────────────────────────
interface ProfileRow {
  column: string
  type: string
  null_pct: number | null
  distinct_count: number | null
  sample_values: string[]
  min_value?: number | string | null
  max_value?: number | string | null
  outlier_count?: number | null
  outlier_pct?: number | null
  histogram?: Array<{ bin_start: number; bin_end: number; count: number }>
}
const profileDataByTable = ref<Record<string, { row_count: number; profile: ProfileRow[] }>>({})
const profileLoading = ref(false)
const showProfile = ref(false)

const profileEntries = computed(() => {
  const entries: Array<{ table: string; data: { row_count: number; profile: ProfileRow[] } }> = []
  for (const table of normalizedSelectedTables.value) {
    const data = profileDataByTable.value[table]
    if (data) entries.push({ table, data })
  }
  return entries
})

function histogramSparkline(histogram: Array<{ count: number }> = []): string {
  if (!histogram.length) return '—'
  const bars = '▁▂▃▄▅▆▇█'
  const max = Math.max(...histogram.map((h) => h.count), 1)
  return histogram
    .map((h) => {
      const idx = Math.min(bars.length - 1, Math.floor((h.count / max) * (bars.length - 1)))
      return bars[idx]
    })
    .join('')
}

async function loadProfile() {
  const tables = normalizedSelectedTables.value
  if (!tables.length) return
  profileLoading.value = true
  try {
    const params: Record<string, string> = {}
    if (schemaConfig.value.source) params.schema = schemaConfig.value.source

    const settled = await Promise.allSettled(
      tables.map(async (table) => {
        const res = await axios.get(`/api/tables/${table}/profile`, { params })
        return { table, data: res.data as { row_count: number; profile: ProfileRow[] } }
      }),
    )

    const next: Record<string, { row_count: number; profile: ProfileRow[] }> = {}
    for (const item of settled) {
      if (item.status === 'fulfilled') {
        next[item.value.table] = item.value.data
      }
    }

    profileDataByTable.value = next
    showProfile.value = Object.keys(next).length > 0
  } catch {
    profileDataByTable.value = {}
    showProfile.value = false
  }
  finally { profileLoading.value = false }
}

// (Removed) Schema Drift / Schema Snapshot / Incremental preview

// ── CASE Expression Builder (§3.1) ──────────────────────────────────────
interface CaseCondition { when: string; then: string }
const showCaseBuilder = ref(false)
const caseBuilderTarget = ref('')  // target column name
const caseBuilderTargetTable = ref('')
const caseConditions = ref<CaseCondition[]>([{ when: '', then: '' }, { when: '', then: '' }])
const caseElse = ref('')

function openCaseBuilder(tableName: string, colName: string) {
  caseBuilderTargetTable.value = tableName
  caseBuilderTarget.value = colName
  caseConditions.value = [{ when: '', then: '' }, { when: '', then: '' }]
  caseElse.value = ''
  showCaseBuilder.value = true
}

function buildCaseExpr(): string {
  const parts = caseConditions.value
    .filter(c => c.when && c.then)
    .map(c => `    WHEN ${c.when} THEN '${c.then}'`)
  if (!parts.length) return ''
  const elseClause = caseElse.value ? `\n    ELSE '${caseElse.value}'` : ''
  return `CASE\n${parts.join('\n')}${elseClause}\nEND`
}

function applyCaseExpr() {
  const expr = buildCaseExpr()
  if (!expr) return
  const col = columns.value.find((c) => c.tableName === caseBuilderTargetTable.value && c.name === caseBuilderTarget.value)
  if (col) col.transform_expr = expr
  showCaseBuilder.value = false
  showAdvancedCols.value = true
}



// (Removed) Source Freshness feature

// Generate dbt test YAML preview (maps raw column names to renamed output aliases & omits empty test lists)
const generatedTestYaml = computed(() => {
  const validRules = dataQualityRules.value.filter(r => r.column && r.test)
  if (!validRules.length) return ''
  const modelName = staging.config.table_name
    ? `stg_${staging.config.table_name.replace(/^stg_/, '')}`
    : 'stg_your_model'
  const renameLookup = new Map<string, string>()
  for (const c of columns.value) {
    const out = (c.rename || '').trim()
    if (out) renameLookup.set(c.name, out)
  }
  const colGroups: Record<string, string[]> = {}
  for (const rule of validRules) {
    const targetCol = renameLookup.get(rule.column) || rule.column
    if (!colGroups[targetCol]) colGroups[targetCol] = []
    const grp = colGroups[targetCol]!
    if (rule.test === 'not_null')   grp.push('          - not_null')
    if (rule.test === 'unique')     grp.push('          - unique')
    if (rule.test === 'accepted_values' && (rule.values || '').trim())
      grp.push(`          - accepted_values:\n              values: [${(rule.values || '').trim()}]`)
    if (rule.test === 'expression' && (rule.expression || '').trim())
      grp.push(`          - expression_is_true:\n              expression: "${(rule.expression || '').trim()}"`)
    if (rule.test === 'range')
      grp.push(`          - dbt_utils.accepted_range:\n              min_value: ${rule.min ?? 0}\n              max_value: ${rule.max ?? 9999}`)
    if (rule.test === 'relationships' && (rule as any).ref_model && (rule as any).ref_column)
      grp.push(`          - relationships:\n              to: ref('${(rule as any).ref_model}')\n              field: ${(rule as any).ref_column}`)
  }
  const nonEmptyEntries = Object.entries(colGroups).filter(([, tests]) => tests.length > 0)
  if (!nonEmptyEntries.length) return ''
  const cols = nonEmptyEntries.map(([col, tests]) =>
    `      - name: ${col}\n        tests:\n${tests.join('\n')}`
  ).join('\n')
  return `models:
  - name: ${modelName}
    columns:
${cols}`
})

// ── Schema selection ────────────────────────────────────────────────────
const schemaConfig = ref({ source: '', target: '' })

// ── Per-table metadata/cache for multi-table staging ─────────────────────
const tablePkMap = ref<Record<string, string[]>>({})
const tablePkSelected = ref<Record<string, string[]>>({})
const tableFkMap = ref<Record<string, any[]>>({})
const copyMsgByTable = ref<Record<string, string>>({})
const dbtRunningByTable = ref<Record<string, boolean>>({})
const dbtOutputByTable = ref<Record<string, string>>({})
const dbtSuccessByTable = ref<Record<string, boolean | null>>({})
const runAllDbtRunning = ref(false)

/** Chính sách khi 🚀 Chạy dbt tất cả (đa bảng) — trùng file model */
type RunAllConflictPolicy = 'overwrite_all' | 'prompt_each' | 'skip_existing'
const runAllConflictMode = ref<RunAllConflictPolicy>('prompt_each')

// ── Trạng thái chạy dbt ──────────────────────────────────────────────────
const dbtRunning = ref(false)
const dbtOutput  = ref('')
const dbtSuccess = ref<boolean | null>(null)
const copyMsg    = ref('')
// (Removed) Debug Console feature

// ── Bước: chỉ hiện column picker sau khi chọn bảng ──────────────────────
const tablesSelected = computed(() => normalizedSelectedTables.value.length > 0)
const businessPkBlockingMessage = computed(() => {
  const tables = normalizedSelectedTables.value
  if (!tables.length || !columns.value.length) return ''
  for (const table of tables) {
    const msg = pkBlockingMessageForTable(table)
    if (msg) return `Bảng ${table}: ${msg}`
  }
  return ''
})
const canGenerateStaging = computed(
  () => Boolean(primaryTable.value) && !staging.loading && !businessPkBlockingMessage.value,
)
const mandatoryAirbyteColumnCandidates = [
  '_ab_cdc_cursor',
  '_ab_cdc_log_file',
  '_ab_cdc_log_pos',
  '_ab_cdc_updated_at',
  '_ab_cdc_deleted_at',
  '_airbyte_extracted_at',
]

function requiredSelectedColumnsForTable(table: string): string[] {
  const required = new Set<string>()
  const pickedPk = tablePkSelected.value[table] ?? []
  const pkBase = pickedPk.length ? pickedPk : (tablePkMap.value[table] ?? [])
  for (const c of pkBase) required.add(c)
  for (const c of mandatoryAirbyteColumnsForTable(table)) required.add(c)
  return Array.from(required)
}

function isRequiredSelectedColumn(table: string, colName: string): boolean {
  return requiredSelectedColumnsForTable(table).includes(colName)
}

function lockedPkColumnsForTable(table: string): string[] {
  // Khoá cứng PK DB: luôn phải được chọn làm PK dedup
  return tablePkMap.value[table] ?? []
}

function isLockedPkColumn(table: string, colName: string): boolean {
  return lockedPkColumnsForTable(table).includes(colName)
}

function mandatoryAirbyteColumnsForTable(table: string): string[] {
  const tableCols = columns.value.filter((c) => c.tableName === table).map((c) => c.name)
  const lowerMap = new Map(tableCols.map((name) => [name.toLowerCase(), name]))
  return mandatoryAirbyteColumnCandidates
    .map((name) => lowerMap.get(name.toLowerCase()))
    .filter((v): v is string => Boolean(v))
}

function isPkCheckboxDisabled(table: string, colName: string): boolean {
  if (isLockedPkColumn(table, colName)) return true
  const selected = pkSelectedForTable(table)
  return selected.length === 1 && selected.includes(colName)
}

function stagingModelNameForTable(tableName: string) {
  const table = (tableName || '').trim()
  if (!table) return ''
  return `stg_${table.replace(/^stg_/, '')}`
}

function stagingSqlFileNameForTable(tableName: string) {
  return `${stagingModelNameForTable(tableName) || 'stg_model'}.sql`
}

const stagingModelName = computed(() => {
  return stagingModelNameForTable(staging.config.table_name || '')
})
const stagingSqlFileName = computed(() => `${stagingModelName.value || 'stg_model'}.sql`)
const previewEntries = computed(() => {
  const entries: Array<{ table: string; preview: StagingPreview }> = []
  for (const table of normalizedSelectedTables.value) {
    const preview = staging.previews?.[table]
    if (preview) entries.push({ table, preview })
  }
  // previews đôi khi key theo tên bảng từ API (khác chuỗi đã chọn) → vòng trên rỗng dù đã sinh SQL
  if (!entries.length && staging.preview?.sql) {
    const map = staging.previews || {}
    const keys = Object.keys(map)
    if (keys.length) {
      for (const k of keys) {
        const p = map[k]
        if (p?.sql) entries.push({ table: (k || '').trim() || primaryTable.value, preview: p })
      }
    } else if (primaryTable.value) {
      entries.push({ table: primaryTable.value, preview: staging.preview })
    }
  }
  return entries
})
const hasBatchErrors = computed(() => Object.keys(staging.batchErrors || {}).length > 0)
/** Có ít nhất 1 preview trong store (kể cả 1 bảng) — dùng UI danh sách + chính sách «Chạy dbt tất cả». */
const hasPreviewEntries = computed(() => previewEntries.value.length > 0)
const multiDbtBusy = computed(
  () => runAllDbtRunning.value || previewEntries.value.some((entry) => dbtRunningByTable.value[entry.table]),
)

function isPendingDbtTable(table: string): boolean {
  return dbtSuccessByTable.value[table] === null && !!dbtOutputByTable.value[table]
}

onMounted(() => {
  db.loadTables('staging')
  // Ensure there is always at least one table selector row
  if (!selectedTables.value.length) {
    selectedTables.value = [staging.config.table_name || '']
  }
  const ctxCfg = conn.configByContext?.['staging']
  schemaConfig.value = {
    source: ctxCfg?.source_schema || conn.currentSourceSchema || schemaConfig.value.source,
    target: ctxCfg?.schema || conn.currentSchema || schemaConfig.value.target
  }
})

// Watch selected tables to load columns
watch(selectedTables, async (tables) => {
  const loadSeq = ++selectedTablesLoadSeq.value
  // Chuẩn hóa + loại bỏ trùng lặp: một bảng chỉ được chọn tối đa 1 lần
  const seen = new Set<string>()
  const normalized = tables.map((t) => (t ?? '').trim())
  const deduped = normalized.map((name) => {
    if (!name) return ''
    if (seen.has(name)) return ''
    seen.add(name)
    return name
  })
  if (deduped.some((v, idx) => v !== (selectedTables.value[idx] ?? ''))) {
    selectedTables.value = deduped
  }

  // Snapshot existing user edits per (tableName, colName) so adding/removing another table
  // never wipes edits (unchecked cols, renames, casts, transforms, DQ rules) on already-loaded tables!
  const prevColsByTable = new Map<string, Map<string, ColRow>>()
  for (const c of columns.value) {
    if (!prevColsByTable.has(c.tableName)) prevColsByTable.set(c.tableName, new Map())
    prevColsByTable.get(c.tableName)!.set(c.name, { ...c })
  }
  const activeTables = deduped.filter((t) => !!t)
  const activeSet = new Set(activeTables)
  staging.config.table_name = activeTables[0] || ''
  if (!activeTables.length) {
    columns.value = []
    dataQualityRules.value = []
    tablePkMap.value = {}
    tablePkSelected.value = {}
    tableFkMap.value = {}
    return
  }

  dbtOutput.value = ''
  dbtSuccess.value = null
  staging.preview = null
  staging.previews = {}
  staging.batchErrors = {}
  copyMsgByTable.value = {}
  dbtOutputByTable.value = {}
  dbtSuccessByTable.value = {}
  dbtRunningByTable.value = {}

  const allCols: ColRow[] = []
  const pkMap: Record<string, string[]> = {}
  const fkMap: Record<string, any[]> = {}
  const loadedTables = await Promise.all(
    activeTables.map(async (table) => {
      // Reuse already-loaded metadata for unchanged tables to avoid redundant fetches & preserve state
      if (prevColsByTable.has(table) && tablePkMap.value[table] !== undefined) {
        return {
          table,
          reusedCols: Array.from(prevColsByTable.get(table)!.values()),
          cols: [] as any[],
          pkColumns: tablePkMap.value[table] ?? [],
          fkColumns: tableFkMap.value[table] ?? [],
          systemColumns: Array.from(prevColsByTable.get(table)!.values())
            .filter((c) => c.isSystem)
            .map((c) => c.name),
        }
      }
      const [cols, pkRes, fkRes, sysRes] = await Promise.all([
        db.loadSchema(table, 'staging'),
        fetchTablePK(table, 'staging').catch(() => ({ data: { pk_columns: [] } })),
        fetchTableFK(table, 'staging').catch(() => ({ data: { fk_columns: [] } })),
        fetchSystemColumns(table, 'staging').catch(() => ({ data: { system_columns: [] } })),
      ])
      return {
        table,
        reusedCols: null as ColRow[] | null,
        cols,
        pkColumns: pkRes.data.pk_columns ?? [],
        fkColumns: fkRes.data.fk_columns ?? [],
        systemColumns: sysRes.data.system_columns ?? [],
      }
    }),
  )
  if (loadSeq !== selectedTablesLoadSeq.value) return

  for (const item of loadedTables) {
    const pkSet = new Set(item.pkColumns)
    const sysSet = new Set(item.systemColumns)
    pkMap[item.table] = item.pkColumns
    fkMap[item.table] = item.fkColumns

    if (item.reusedCols) {
      allCols.push(...item.reusedCols)
    } else {
      allCols.push(
        ...item.cols.map((c) => ({
          ...c,
          is_primary: pkSet.has(c.name),
          selected: staging.config.exclude_system_cols ? !sysSet.has(c.name) : true,
          rename: '',
          cast: '',
          transform_expr: '',
          isSystem: sysSet.has(c.name),
          tableName: item.table,
        })),
      )
    }
  }
  // Keep DQ rules whose column still exists in any active table
  const allColNames = new Set(allCols.map((c) => c.name))
  dataQualityRules.value = dataQualityRules.value.filter(
    (r) => !r.column || allColNames.has(r.column),
  )
  for (const k of Object.keys(sampleDataByTable.value)) {
    if (!activeSet.has(k)) delete sampleDataByTable.value[k]
  }
  for (const k of Object.keys(profileDataByTable.value)) {
    if (!activeSet.has(k)) delete profileDataByTable.value[k]
  }

  tablePkMap.value = pkMap
  const nextPkSelected: Record<string, string[]> = {}
  for (const table of activeTables) {
    const current = tablePkSelected.value[table] ?? []
    const tableCols = allCols.filter((c) => c.tableName === table).map((c) => c.name)
    const validCurrent = current.filter((c) => tableCols.includes(c))
    nextPkSelected[table] = validCurrent.length
      ? validCurrent
      : (pkMap[table] ?? [])
  }
  tablePkSelected.value = nextPkSelected
  tableFkMap.value = fkMap
  const firstActiveTable = activeTables[0]
  staging.config.pk_columns = firstActiveTable ? (tablePkSelected.value[firstActiveTable] ?? pkMap[firstActiveTable] ?? []) : []
  staging.config.fk_columns = firstActiveTable ? ((fkMap[firstActiveTable] ?? []) as any) : []
  columns.value = allCols
  // Luôn giữ selected=true cho cột bắt buộc (PK dedup + CDC/Airbyte required)
  const requiredByTable: Record<string, Set<string>> = {}
  for (const table of activeTables) {
    requiredByTable[table] = new Set([
      ...(tablePkSelected.value[table] ?? []),
      ...mandatoryAirbyteColumnsForTable(table),
    ])
  }
  columns.value = columns.value.map((c) => {
    const required = requiredByTable[c.tableName]
    if (!required || !required.has(c.name)) return c
    return c.selected ? c : { ...c, selected: true }
  })

  const firstTable = activeTables[0]
  const firstTableCols = allCols
    .filter((c) => c.tableName === firstTable)
    .map((c) => c.name)
  const uniqueFirstCols = Array.from(new Set(firstTableCols))
  if (uniqueFirstCols.length) {
    if (!previewSelectedColumns.value.length) {
      previewSelectedColumns.value = uniqueFirstCols.slice(0, Math.min(8, uniqueFirstCols.length))
    }
    if (previewFilterCol.value && !uniqueFirstCols.includes(previewFilterCol.value)) previewFilterCol.value = ''
    if (previewSortCol.value && !uniqueFirstCols.includes(previewSortCol.value)) previewSortCol.value = ''
  }

}, { deep: true })

watch(() => db.tables, (tables) => {
  if (!selectedTables.value.length) {
    selectedTables.value = ['']
    return
  }
  const valid = new Set((tables || []).map((t) => (t ?? '').trim()))
  let changed = false
  const next = selectedTables.value.map((t) => {
    const name = (t ?? '').trim()
    if (!name) return ''
    if (valid.has(name)) return name
    changed = true
    return ''
  })
  if (changed) {
    selectedTables.value = next.length ? next : ['']
  }
}, { deep: true })

function addTable() {
  selectedTables.value.push('')
}

function removeTable(index: number) {
  selectedTables.value.splice(index, 1)
  // Update staging config
  staging.config.table_name = primaryTable.value
}

function resetStagingUi() {
  staging.reset()
  columns.value = []
  selectedTables.value = ['']
  dataQualityRules.value = []
  showPreview.value = false
  showProfile.value = false
  sampleDataByTable.value = {}
  profileDataByTable.value = {}
  dbtOutput.value = ''
  dbtSuccess.value = null
  copyMsg.value = ''
  copyMsgByTable.value = {}
  dbtOutputByTable.value = {}
  dbtSuccessByTable.value = {}
  dbtRunningByTable.value = {}
}

function selectAllTables() {
  // Chọn hết các bảng hiện có trong schema nguồn
  const all = (db.tables || []).map((t) => (t ?? '').trim()).filter(Boolean)
  selectedTables.value = all.length ? all : ['']
}

const visibleCols = ref<ColRow[]>([])
watch([columns, showSystem], () => {
  visibleCols.value = showSystem.value ? columns.value : columns.value.filter((c) => !c.isSystem)
}, { immediate: true })

const visibleColsByTable = computed(() => {
  const groups: Array<{ table: string; columns: ColRow[] }> = []
  for (const table of normalizedSelectedTables.value) {
    const tableCols = visibleCols.value.filter((c) => c.tableName === table)
    if (tableCols.length) groups.push({ table, columns: tableCols })
  }
  return groups
})

function syncConfig() {
  const config = buildConfigForTable(primaryTable.value)
  Object.assign(staging.config, config)
}

function buildConfigForTable(tableName: string): StagingConfig {
  const table = (tableName || '').trim()
  const tableColumns = columns.value.filter((c) => c.tableName === table)
  const selectedTableColumns = new Set(tableColumns.filter((c) => c.selected).map((c) => c.name))

  const excludeColumns = tableColumns.filter((c) => !c.selected).map((c) => c.name)
  const renames: Record<string, string> = {}
  for (const c of tableColumns) {
    if (c.rename && c.rename !== c.name) renames[c.name] = c.rename
  }

  // Build column_transforms from cast/expression fields
  const transforms: Record<string, { cast?: string; expression?: string }> = {}
  for (const c of tableColumns) {
    if (c.selected && (c.cast || c.transform_expr)) {
      transforms[c.name] = {}
      if (c.cast) transforms[c.name]!.cast = c.cast
      if (c.transform_expr) transforms[c.name]!.expression = c.transform_expr
    }
  }

  return {
    ...staging.config,
    table_name: table,
    source_schema: schemaConfig.value.source || conn.currentSourceSchema || undefined,
    pk_columns: tablePkSelected.value[table] ?? tablePkMap.value[table] ?? [],
    fk_columns: (tableFkMap.value[table] ?? []) as any,
    exclude_columns: excludeColumns,
    rename_map: renames,
    column_transforms: transforms,
    data_quality_rules: dataQualityRules.value
      .filter((r) => r.column && selectedTableColumns.has(r.column))
      .map((r) => ({ ...r })),
  }
}

function togglePkColumn(table: string, colName: string, checked: boolean) {
  const current = new Set(tablePkSelected.value[table] ?? [])
  const locked = new Set(lockedPkColumnsForTable(table))
  if (checked) current.add(colName)
  else {
    if (locked.has(colName)) return
    if (current.size <= 1 && current.has(colName)) return
    current.delete(colName)
  }

  // Re-apply các PK bị khoá để tránh lệch state
  for (const c of locked) current.add(c)
  tablePkSelected.value = {
    ...tablePkSelected.value,
    [table]: Array.from(current),
  }

  // PK dedup là cột bắt buộc trong output staging: luôn giữ selected=true
  columns.value = columns.value.map((c) => {
    if (c.tableName !== table) return c
    if (!isRequiredSelectedColumn(table, c.name)) return c
    return c.selected ? c : { ...c, selected: true }
  })
}

function pkSelectedForTable(table: string): string[] {
  return tablePkSelected.value[table] ?? []
}

function pkBlockingMessageForTable(table: string): string {
  const picked = tablePkSelected.value[table] ?? []
  if (picked.length) return ''
  const dbPk = tablePkMap.value[table] ?? []
  if (dbPk.length) return `Cần chọn ít nhất 1 PK dedup. Gợi ý dùng PK DB (${dbPk.join(', ')}).`
  return 'Cần chọn ít nhất 1 PK dedup (business key) để dedup đúng dữ liệu.'
}

watch(
  [columns, tablePkSelected],
  () => {
    // Đồng bộ an toàn:
    // 1) PK DB luôn được giữ trong PK dedup
    // 2) PK dedup luôn selected=true ở output
    let pkChanged = false
    const nextPkSelected: Record<string, string[]> = { ...tablePkSelected.value }
    for (const table of normalizedSelectedTables.value) {
      const current = new Set(nextPkSelected[table] ?? [])
      const lockedPk = lockedPkColumnsForTable(table)
      let localChanged = false
      for (const pk of lockedPk) {
        if (!current.has(pk)) {
          current.add(pk)
          localChanged = true
        }
      }
      if (localChanged) {
        nextPkSelected[table] = Array.from(current)
        pkChanged = true
      }
    }
    if (pkChanged) {
      tablePkSelected.value = nextPkSelected
      return
    }

    const requiredByTable: Record<string, Set<string>> = {}
    for (const table of normalizedSelectedTables.value) {
      requiredByTable[table] = new Set(requiredSelectedColumnsForTable(table))
    }
    let changed = false
    const next = columns.value.map((c) => {
      const req = requiredByTable[c.tableName]
      if (!req || !req.has(c.name)) return c
      if (c.selected) return c
      changed = true
      return { ...c, selected: true }
    })
    if (changed) columns.value = next
  },
  { deep: true },
)

async function generate() {
  const tables = normalizedSelectedTables.value
  if (!tables.length) return

  dbtOutput.value = ''
  dbtSuccess.value = null
  if (tables.length === 1) {
    syncConfig()
    await staging.generate()
    return
  }

  await staging.generateBatch(tables.map((table) => buildConfigForTable(table)))
}

// ── Copy SQL ──────────────────────────────────────────────────────────────
async function copySql(sql: string) {
  try {
    await navigator.clipboard.writeText(sql)
    copyMsg.value = '✓ Đã copy!'
    setTimeout(() => { copyMsg.value = '' }, 2000)
  } catch {
    copyMsg.value = '✗ Không copy được'
  }
}

async function copySqlForTable(table: string, sql: string) {
  try {
    await navigator.clipboard.writeText(sql)
    copyMsgByTable.value[table] = '✓ Đã copy!'
    setTimeout(() => {
      copyMsgByTable.value[table] = ''
    }, 2000)
  } catch {
    copyMsgByTable.value[table] = '✗ Không copy được'
  }
}

// ── Download SQL ──────────────────────────────────────────────────────────
function downloadSql(sql: string, name: string) {
  const blob = new Blob([sql], { type: 'text/plain' })
  const url  = URL.createObjectURL(blob)
  const a    = document.createElement('a')
  a.href     = url
  a.download = name
  a.click()
  URL.revokeObjectURL(url)
}

const saveLoading = ref(false)
async function saveToProject() {
  if (!staging.preview?.sql || !stagingModelName.value) return
  saveLoading.value = true
  try {
    await dbtPersistRun({
      kind: 'staging',
      models: [
        { name: stagingModelName.value, sql: staging.preview.sql },
      ],
      ...(schemaConfig.value.target && { schema: schemaConfig.value.target }),
      ...(schemaConfig.value.source && { source_schema: schemaConfig.value.source }),
    })
    downloadSql(staging.preview.sql, stagingSqlFileName.value)
  } catch (e: any) {
    copyMsg.value = '✗ Lưu lỗi: ' + (e.message || '')
    setTimeout(() => { copyMsg.value = '' }, 3000)
  } finally {
    saveLoading.value = false
  }
}

async function saveToProjectForTable(table: string) {
  const preview = staging.previews[table]
  const modelName = stagingModelNameForTable(table)
  if (!preview?.sql || !modelName) return
  saveLoading.value = true
  try {
    await dbtPersistRun({
      kind: 'staging',
      models: [
        { name: modelName, sql: preview.sql },
      ],
      ...(schemaConfig.value.target && { schema: schemaConfig.value.target }),
      ...(schemaConfig.value.source && { source_schema: schemaConfig.value.source }),
    })
    downloadSql(preview.sql, stagingSqlFileNameForTable(table))
  } catch (e: any) {
    copyMsg.value = '✗ Lưu lỗi: ' + (e.message || '')
    setTimeout(() => { copyMsg.value = '' }, 3000)
  } finally {
    saveLoading.value = false
  }
}

// ── Chạy dbt ──────────────────────────────────────────────────────────────
async function runDbt() {
  if (!staging.preview?.sql || !stagingModelName.value) return
  dbtRunning.value  = true
  dbtOutput.value   = ''
  dbtSuccess.value  = null
  try {
    const data = await dbtPersistRun({
      kind: 'staging',
      name: stagingModelName.value,
      sql: staging.preview.sql,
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

async function runDbtForTable(table: string, runAllPolicy?: RunAllConflictPolicy) {
  const preview = staging.previews[table]
  const baseModel = stagingModelNameForTable(table)
  if (!preview || !baseModel) return

  let persistOpts: DbtPersistRunOptions | undefined
  if (runAllPolicy === 'overwrite_all') persistOpts = { overwrite_models: true }
  else if (runAllPolicy === 'skip_existing') persistOpts = { skip_existing: true }
  else if (runAllPolicy === 'prompt_each') persistOpts = { onConflictCancel: 'skip' }

  dbtRunningByTable.value[table] = true
  dbtSuccessByTable.value[table] = null
  dbtOutputByTable.value[table] = ''

  try {
    const data = await dbtPersistRun(
      {
        kind: 'staging',
        name: baseModel,
        sql: preview.sql,
        ...(schemaConfig.value.target && { schema: schemaConfig.value.target }),
        ...(schemaConfig.value.source && { source_schema: schemaConfig.value.source }),
      },
      persistOpts,
    )

    if ('skipped_existing' in data && data.skipped_existing) {
      dbtSuccessByTable.value[table] = true
      dbtOutputByTable.value[table] =
        (typeof data.message === 'string' && data.message) ||
        '⏭ Đã bỏ qua — file model đã tồn tại (không ghi, không chạy dbt).'
      return
    }
    if ('user_cancelled' in data && data.user_cancelled) {
      dbtSuccessByTable.value[table] = true
      dbtOutputByTable.value[table] =
        '⏭ Đã hủy xử lý trùng file — không ghi, không chạy dbt cho bảng này.'
      return
    }

    dbtSuccessByTable.value[table] = Boolean(data.success)
    const batchLine = data.batch_id ? `\n[batch_id: ${data.batch_id}]` : ''
    dbtOutputByTable.value[table] = [data.stdout, data.stderr].filter(Boolean).join('\n').trim() + batchLine ||
      (data.success ? `✓ dbt run thành công!${batchLine}` : `✗ dbt run thất bại.${batchLine}`)
  } catch (e: any) {
    dbtSuccessByTable.value[table] = false
    dbtOutputByTable.value[table] = e.message
  } finally {
    dbtRunningByTable.value[table] = false
  }
}

/**
 * Chạy tuần tự từng bảng:
 * - Log hiển thị ngay trên từng card khi đến lượt
 * - Conflict xử lý theo từng file (không hỏi dồn cả lô)
 */
async function runDbtAllTables() {
  const entries = previewEntries.value
  if (!entries.length) return

  runAllDbtRunning.value = true
  const policy = runAllConflictMode.value

  for (const entry of entries) {
    dbtSuccessByTable.value[entry.table] = null
    dbtOutputByTable.value[entry.table] = '⏳ Đang chờ đến lượt chạy...'
  }

  try {
    for (const entry of entries) {
      await runDbtForTable(entry.table, policy)
    }
  } finally {
    runAllDbtRunning.value = false
  }
}
</script>

<template>
  <div class="stg-view">
    <header class="page-hdr">
      <div>
        <h1>Staging Builder</h1>
        <p>Raw / Airbyte → staging: làm sạch kỹ thuật, CDC soft delete, full-history + latest-dedup cho Dim/Fact.</p>
      </div>
    </header>

    <details class="card stg-theory">
      <summary>Staging làm gì? (mở rộng)</summary>
      <ul class="stg-theory-list">
        <li><strong>Không đổi nghiệp vụ</strong> — chỉ chuẩn hoá kỹ thuật.</li>
        <li><strong>Làm sạch</strong> — trim, cast; có thể loại cột hệ thống.</li>
        <li><strong>CDC</strong> — <code>is_deleted</code> / <code>deleted_at</code> từ xóa mềm nguồn.</li>
        <li><strong>Hai lớp</strong> — <code>stg_*</code> full-history và <code>stg_*_latest</code> dedup.</li>
        <li><strong>Đa bảng</strong> — mỗi bảng một SQL / kết quả riêng.</li>
      </ul>
    </details>

    <div v-if="!conn.connected" class="alert-warn">
      ⚠️ Chưa kết nối database.
      <button type="button" class="link-btn" @click="router.push('/')">Kết nối ngay →</button>
    </div>

    <SchemaSelector v-model="schemaConfig" context="staging" />

    <p class="stg-naming-hint">
      <strong>Quy ước tên staging (cố định):</strong> mỗi bảng nguồn → model
      <code>stg_&lt;tên bảng&gt;</code> (file <code>models/staging/stg_….sql</code>;
      <code>dbt run --select</code> / Airflow dùng đúng tên đó).
      Ở tab Dimension và Fact bạn có thể <em>đặt tên model</em> (<code>dim_</code> / <code>fact_</code>) — tên đó vừa là file SQL vừa là tên bảng mặc định trong DB.
    </p>

    <!-- Bước 1: chỉ chọn bảng -->
    <section class="card stg-step" aria-labelledby="stg-step-src">
      <div class="step-header" id="stg-step-src">
        <span class="step-num">1</span>
        <span>Chọn bảng nguồn</span>
        <span class="step-note">Ít nhất 1 bảng</span>
      </div>

      <div v-if="normalizedSelectedTables.length > 1" class="multi-table-banner">
        <strong>Đa bảng</strong>
        <span v-for="(t, i) in normalizedSelectedTables" :key="i" class="table-chip">{{ t }}</span>
        <span class="muted">— mapping &amp; SQL riêng từng bảng</span>
      </div>

      <div class="source-list">
        <div v-for="(_, i) in selectedTables" :key="i" class="source-row">
          <span v-if="selectedTables.length > 1" class="row-label">#{{ i + 1 }}</span>
          <select
            :id="`stg-source-table-${i}`"
            :name="`stg_source_table_${i}`"
            :aria-label="`Chọn bảng nguồn #${i + 1}`"
            v-model="selectedTables[i]"
            class="source-select"
            :disabled="db.loading"
          >
            <option value="">-- Chọn bảng --</option>
            <option v-for="t in availableTablesForRow(i)" :key="t" :value="t">{{ t }}</option>
          </select>
          <button
            v-if="selectedTables.length > 1"
            type="button"
            class="btn btn-outline btn-sm icon-only"
            title="Xóa dòng"
            @click="removeTable(i)"
          >
            ✕
          </button>
        </div>
      </div>
      <div class="src-actions mt8">
        <button type="button" class="btn btn-outline btn-sm" @click="addTable">+ Thêm bảng nguồn</button>
        <button type="button" class="btn btn-outline btn-sm" :disabled="db.loading || !db.tables.length" @click="selectAllTables">
          Chọn hết trong schema
        </button>
      </div>
      <span v-if="db.loading" class="field-hint">Đang tải danh sách bảng…</span>
      <span v-else-if="!db.tables.length && conn.connected" class="field-hint">
        Không có bảng — kiểm tra {{ conn.schemaTerm.toLowerCase() }} nguồn.
      </span>
    </section>

    <!-- Bước 2: tuỳ chọn (sau khi đã chọn bảng) -->
    <section v-if="tablesSelected" class="card stg-step mt12" aria-labelledby="stg-step-opt">
      <div class="step-header" id="stg-step-opt">
        <span class="step-num">2</span>
        <span>Tuỳ chọn staging</span>
      </div>
      <div class="model-grid">
        <div class="form-group">
          <label for="stg-materialization">Materialization</label>
          <select id="stg-materialization" name="stg_materialization" v-model="staging.config.materialization" class="full-width">
            <option value="incremental">Incremental</option>
            <option value="table">Table</option>
            <option value="view">View</option>
          </select>
        </div>
        <div class="form-group span-2 muted-hint">
          <span class="hint-inline">Khuyến nghị <strong>Incremental</strong> cho luồng CDC / Airbyte.</span>
        </div>
        <label class="checkbox-label span-2">
          <input type="checkbox" v-model="staging.config.cdc_soft_delete" />
          CDC soft delete — sinh <code>is_deleted</code> / <code>deleted_at</code>
          <HelpTooltip
            text="Dùng cột CDC xóa mềm (vd. _ab_cdc_deleted_at) để is_deleted = true khi bản ghi đã xóa ở nguồn."
            position="right"
          />
        </label>
        <label class="checkbox-label span-2">
          <input type="checkbox" v-model="staging.config.exclude_system_cols" />
          Loại bỏ cột hệ thống tự động (không đưa vào staging)
        </label>
      </div>
      <div class="quick-actions mt12">
        <button type="button" class="btn btn-outline btn-sm" :disabled="sampleLoading" @click="loadPreview">
          {{ sampleLoading ? '⏳…' : '👁 Mẫu dữ liệu' }}
        </button>
        <button type="button" class="btn btn-outline btn-sm" :disabled="profileLoading" @click="loadProfile">
          {{ profileLoading ? '⏳…' : '📊 Phân tích cột' }}
        </button>
      </div>
    </section>

    <!-- Data Sample Preview panel (§4.2) -->
    <div v-if="showPreview && sampleEntries.length" class="card stg-panel mt12">
      <div class="step-header-row">
        <div class="step-header panel-title">👁 Mẫu dữ liệu — {{ sampleEntries.length }} bảng</div>
        <button type="button" class="btn-icon" @click="showPreview = false">✕</button>
      </div>
      <div class="preview-controls mt8">
        <div class="preview-controls-row">
          <input
            v-model="previewSearch"
            class="preview-input"
            placeholder="🔎 Search toàn cột"
            @keyup.enter="applyPreviewFilters"
          />
          <select v-model="previewFilterCol" class="preview-select">
            <option value="">Filter column</option>
            <option v-for="col in previewAvailableColumns" :key="col" :value="col">{{ col }}</option>
          </select>
          <input
            v-model="previewFilterVal"
            class="preview-input"
            placeholder="Filter value"
            @keyup.enter="applyPreviewFilters"
          />
          <select v-model="previewSortCol" class="preview-select">
            <option value="">Sort column</option>
            <option v-for="col in previewAvailableColumns" :key="`sort-${col}`" :value="col">{{ col }}</option>
          </select>
          <select v-model="previewSortDir" class="preview-select narrow">
            <option value="asc">ASC</option>
            <option value="desc">DESC</option>
          </select>
          <select v-model.number="previewLimit" class="preview-select narrow" @change="applyPreviewFilters">
            <option :value="10">10</option>
            <option :value="20">20</option>
            <option :value="50">50</option>
            <option :value="100">100</option>
          </select>
          <label class="checkbox-label">
            <input type="checkbox" v-model="previewRandom" /> Random
          </label>
          <button type="button" class="btn btn-outline btn-sm" @click="applyPreviewFilters">Áp dụng</button>
          <button type="button" class="btn btn-outline btn-sm" @click="resetPreviewFilters">Reset</button>
        </div>
        <details class="preview-columns-picker mt8">
          <summary>📌 Chọn cột trả về ({{ previewSelectedColumns.length || previewAvailableColumns.length }})</summary>
          <div class="preview-columns-grid mt8">
            <label v-for="col in previewAvailableColumns" :key="`pick-${col}`" class="preview-col-item">
              <input
                type="checkbox"
                :checked="previewSelectedColumns.includes(col)"
                @change="togglePreviewColumn(col)"
              />
              <span>{{ col }}</span>
            </label>
          </div>
        </details>
      </div>
      <div v-for="entry in sampleEntries" :key="`sample-${entry.table}`" class="mt8">
        <div class="step-header" style="margin-bottom:4px">
          {{ entry.table }}
          <span class="field-hint">({{ entry.data.returned ?? entry.data.rows.length }}/{{ entry.data.filtered_count ?? entry.data.rows.length }} hàng)</span>
        </div>
        <div class="preview-table-wrap">
          <table class="preview-table">
            <thead><tr><th v-for="col in entry.data.columns" :key="`${entry.table}-${col}`">{{ col }}</th></tr></thead>
            <tbody>
              <tr v-for="(row, i) in entry.data.rows" :key="`${entry.table}-r-${i}`">
                <td v-for="(val, j) in row" :key="`${entry.table}-c-${i}-${j}`" :class="val === null ? 'null-cell' : ''">
                  {{ val === null ? 'NULL' : String(val).substring(0, 80) }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div v-if="primarySampleData" class="preview-footer mt8">
        <span class="field-hint">
          Offset: {{ previewOffset }} · Total filtered ({{ primaryTable }}): {{ primarySampleData.filtered_count ?? primarySampleData.rows.length }}
        </span>
        <div class="preview-pager">
          <button type="button" class="btn btn-outline btn-sm" :disabled="!canPreviewPrev || sampleLoading" @click="prevPreviewPage">← Trang trước</button>
          <button type="button" class="btn btn-outline btn-sm" :disabled="!canPreviewNext || sampleLoading" @click="nextPreviewPage">Trang sau →</button>
        </div>
      </div>
    </div>

    <!-- Data Profiling panel (§3.2) -->
    <div v-if="showProfile && profileEntries.length" class="card stg-panel mt12">
      <div class="step-header-row">
        <div class="step-header panel-title">📊 Phân tích cột — {{ profileEntries.length }} bảng</div>
        <button type="button" class="btn-icon" @click="showProfile = false">✕</button>
      </div>
      <div v-for="entry in profileEntries" :key="`profile-${entry.table}`" class="mt8">
        <div class="step-header" style="margin-bottom:4px">
          {{ entry.table }}
          <span class="field-hint">({{ entry.data.row_count.toLocaleString() }} hàng)</span>
        </div>
        <div class="profile-table-wrap">
          <table class="profile-table">
            <thead>
              <tr>
                <th>Cột</th><th>Kiểu</th><th>Null %</th><th>Distinct</th><th>Min / Max</th><th>Outlier</th><th>Histogram</th><th>Mẫu giá trị</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="p in entry.data.profile" :key="`${entry.table}-${p.column}`">
                <td class="col-name-cell">{{ p.column }}</td>
                <td class="type-cell">{{ p.type }}</td>
                <td>
                  <span :class="['null-badge', p.null_pct !== null && p.null_pct > 50 ? 'high' : p.null_pct !== null && p.null_pct > 10 ? 'mid' : 'low']">
                    {{ p.null_pct !== null ? p.null_pct + '%' : '?' }}
                  </span>
                </td>
                <td>{{ p.distinct_count !== null ? p.distinct_count.toLocaleString() : '?' }}</td>
                <td class="type-cell">
                  <span>{{ p.min_value ?? '—' }}</span>
                  <span> / </span>
                  <span>{{ p.max_value ?? '—' }}</span>
                </td>
                <td>
                  <span v-if="p.outlier_pct != null" class="null-badge" :class="(p.outlier_pct ?? 0) > 20 ? 'high' : (p.outlier_pct ?? 0) > 5 ? 'mid' : 'low'">
                    {{ p.outlier_pct }}%
                  </span>
                  <span v-else>—</span>
                </td>
                <td class="type-cell">
                  <code>{{ histogramSparkline(p.histogram || []) }}</code>
                </td>
                <td class="sample-cell">
                  <span v-for="v in p.sample_values.slice(0, 4)" :key="`${entry.table}-${p.column}-${v}`" class="sample-tag">{{ v }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <!-- Removed: Incremental impact preview -->

    <!-- CASE Expression Builder modal (§3.1) -->
    <div v-if="showCaseBuilder" class="modal-overlay" @click.self="showCaseBuilder = false">
      <div class="modal-card">
        <div class="modal-header">
          🔀 CASE Expression Builder — <code>{{ caseBuilderTargetTable }}.{{ caseBuilderTarget }}</code>
          <button type="button" class="btn-icon" @click="showCaseBuilder = false">✕</button>
        </div>
        <div class="modal-body">
          <p class="hint-text">Xây dựng biểu thức CASE WHEN không cần viết SQL thủ công.</p>
          <div v-for="(cond, i) in caseConditions" :key="i" class="case-row">
            <span class="case-label">WHEN</span>
            <input v-model="cond.when" placeholder="status = 'A'" class="case-input" />
            <span class="case-label">THEN</span>
            <input v-model="cond.then" placeholder="Active" class="case-input" />
            <button type="button" class="btn-icon" @click="caseConditions.splice(i, 1)">🗑</button>
          </div>
          <button type="button" class="btn btn-outline btn-sm mt8" @click="caseConditions.push({ when: '', then: '' })">+ Thêm điều kiện</button>
          <div class="case-row mt8">
            <span class="case-label">ELSE</span>
            <input v-model="caseElse" placeholder="'Unknown'" class="case-input" style="flex:1" />
          </div>
          <div class="case-preview mt8">
            <div class="yaml-preview-header">Biểu thức SQL sinh ra:</div>
            <pre class="yaml-code">{{ buildCaseExpr() || '(chưa có điều kiện)' }}</pre>
          </div>
        </div>
        <div class="modal-footer">
          <button type="button" class="btn btn-primary" @click="applyCaseExpr">✅ Áp dụng</button>
          <button type="button" class="btn btn-outline" @click="showCaseBuilder = false">Huỷ</button>
        </div>
      </div>
    </div>

    <!-- Bước 3–4: sau khi chọn bảng -->
    <template v-if="tablesSelected">
      <div v-if="columns.length" class="card stg-step mt12">
        <div class="step-header"><span class="step-num">3</span> Ánh xạ cột</div>
        <p class="field-hint mt8">
          Cột <strong>PK dedup (bắt buộc)</strong>: dùng để nhóm bản ghi cùng một thực thể trong
          <code>stg_*_latest</code> trước khi lấy dòng mới nhất. Không chọn PK dedup sẽ dễ bị trùng/mất dòng khi có nhiều sự kiện CDC.
          Gợi ý: ưu tiên chọn cột có biểu tượng 🔑 (PK DB) vì thường là định danh ổn định nhất.
        </p>
        <div class="tbl-toolbar">
          <span class="count-badge">{{ columns.filter(c => c.selected).length }}/{{ columns.length }} cột được chọn</span>
          <div style="display:flex;gap:8px;align-items:center">
            <label class="checkbox-label">
              <input type="checkbox" v-model="showSystem" />
              Hiện cột hệ thống
            </label>
            <button type="button" class="btn btn-outline btn-sm" @click="showAdvancedCols = !showAdvancedCols">
              {{ showAdvancedCols ? '▲ Ẩn' : '▼ Nâng cao (Cast/Transform)' }}
            </button>
          </div>
        </div>
        <div v-for="group in visibleColsByTable" :key="`map-${group.table}`" class="mt8">
          <div class="step-header-row" style="margin-bottom:6px">
            <div class="step-header" style="margin-bottom:0">📌 {{ group.table }}</div>
            <span class="count-badge">
              {{ group.columns.filter(c => c.selected).length }}/{{ group.columns.length }} cột
            </span>
          </div>
          <p v-if="pkBlockingMessageForTable(group.table)" class="error-text" style="margin: 0 0 8px 0;">
            ⚠️ {{ pkBlockingMessageForTable(group.table) }}
          </p>
          <div class="preview-table-wrap">
            <table class="preview-table mapping-table">
              <thead>
                <tr>
                  <th style="width:36px">✓</th>
                  <th>Tên cột</th>
                  <th>Bảng</th>
                  <th>Kiểu dữ liệu</th>
                  <th style="min-width:96px">
                    PK dedup
                  </th>
                  <th>Đổi tên thành</th>
                  <template v-if="showAdvancedCols">
                    <th>
                      Cast sang kiểu
                      <HelpTooltip text="Ép kiểu dữ liệu SQL, vd: INTEGER, DATE, VARCHAR(100). Sinh ra CAST(col AS kiểu)." />
                    </th>
                    <th>
                      Expression
                      <HelpTooltip text="Biểu thức SQL thay thế toàn bộ cột, vd: UPPER(name), amount / 100. Dùng khi cần transform phức tạp." />
                    </th>
                  </template>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="col in group.columns"
                  :key="`${col.tableName}-${col.name}`"
                  :class="{ 'row-system': col.isSystem }"
                >
                  <td>
                    <input
                      type="checkbox"
                      v-model="col.selected"
                      :disabled="isRequiredSelectedColumn(col.tableName, col.name)"
                      :title="isRequiredSelectedColumn(col.tableName, col.name) ? 'Cột bắt buộc (PK dedup)' : undefined"
                    />
                  </td>
                  <td>{{ col.name }}</td>
                  <td><code>{{ col.tableName }}</code></td>
                  <td><code>{{ col.type }}</code></td>
                  <td>
                    <label class="pk-inline">
                      <input
                        type="checkbox"
                        :checked="pkSelectedForTable(col.tableName).includes(col.name)"
                        :disabled="isPkCheckboxDisabled(col.tableName, col.name)"
                        :title="isLockedPkColumn(col.tableName, col.name) ? 'PK DB bắt buộc' : (isPkCheckboxDisabled(col.tableName, col.name) ? 'Phải giữ ít nhất 1 PK dedup' : undefined)"
                        @change="(e) => togglePkColumn(col.tableName, col.name, (e.target as HTMLInputElement).checked)"
                      />
                      <span v-if="col.is_primary" title="PK theo Postgres (nếu có)">🔑</span>
                    </label>
                  </td>
                  <td><input type="text" v-model="col.rename" :placeholder="col.name" style="width:100%" /></td>
                  <template v-if="showAdvancedCols">
                    <td>
                      <input
                        type="text"
                        v-model="col.cast"
                        placeholder="INTEGER, DATE…"
                        style="width:100%"
                        :disabled="!!col.transform_expr"
                      />
                    </td>
                    <td style="display:flex;gap:4px;align-items:center">
                      <input
                        type="text"
                        v-model="col.transform_expr"
                        placeholder="UPPER(col), col / 100…"
                        style="flex:1"
                        :disabled="!!col.cast"
                      />
                      <button
                        type="button"
                        class="btn-icon"
                        title="🔀 CASE builder"
                        @click="openCaseBuilder(col.tableName, col.name)"
                        :disabled="!!col.cast"
                      >
                        🔀
                      </button>
                    </td>
                  </template>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
        <!-- Hint khi advanced mode bật -->
        <p v-if="showAdvancedCols" class="field-hint mt8">
          💡 Cast và Expression loại trừ nhau — nếu có Expression thì Expression được ưu tiên và Cast bị bỏ qua.
        </p>
        <p class="field-hint mt8">
          🔒 Cột được chọn làm <strong>PK dedup</strong> sẽ tự động được giữ trong output staging và không thể bỏ chọn.
        </p>
        <p class="field-hint mt8">
          🔒 Cột có biểu tượng <strong>🔑 (PK DB)</strong> luôn bị khóa ở mục PK dedup và bắt buộc được chọn.
        </p>
        <p class="field-hint mt8">
          🔒 Cột CDC/Airbyte bắt buộc (<code>_ab_cdc_*</code>, <code>_airbyte_extracted_at</code> nếu có) luôn được giữ để DIM nhận biết thay đổi/xóa.
        </p>
      </div>
      <div v-else-if="tablesSelected" class="card stg-step mt12 loading-card">
        <span class="spinner">⏳</span> Đang tải danh sách cột…
      </div>

      <!-- Bước 3: Data Quality Rules -->
      <div v-if="columns.length" class="card stg-step mt12">
        <div class="step-header-row">
          <div class="step-header" style="margin-bottom:0">
            <span class="step-num">4</span> Quy tắc chất lượng (dbt tests)
            <HelpTooltip text="Định nghĩa các kiểm tra dbt cho cột. Sẽ sinh ra file schema.yml với tests tương ứng (not_null, unique, accepted_values...)." position="right" />
          </div>
          <button type="button" class="btn btn-outline btn-sm" @click="addQualityRule">+ Thêm rule</button>
        </div>
        <div v-if="dataQualityRules.length" class="quality-rules-table mt8">
          <div class="qr-header">
            <span>Cột</span><span>Loại kiểm tra</span><span>Giá trị / Cấu hình</span><span></span>
          </div>
          <div v-for="(rule, i) in dataQualityRules" :key="i" class="qr-row">
            <select :id="`dq-col-${i}`" :name="`dq_col_${i}`" aria-label="Cột kiểm tra" v-model="rule.column">
              <option value="">-- Chọn cột --</option>
              <option v-for="col in columns.filter(c => c.selected)" :key="`${col.tableName}-${col.name}`" :value="col.name">
                {{ col.rename ? `${col.rename} (từ ${col.name})` : col.name }}
              </option>
            </select>
            <select :id="`dq-test-${i}`" :name="`dq_test_${i}`" aria-label="Loại kiểm tra" v-model="rule.test">
              <option v-for="t in qualityTestOptions" :key="t.value" :value="t.value">{{ t.label }}</option>
            </select>
            <div class="qr-config">
              <input v-if="rule.test === 'accepted_values'" v-model="rule.values" placeholder="'a','b','c' (phân cách bằng dấu phẩy)" />
              <input v-else-if="rule.test === 'expression'" v-model="rule.expression" placeholder="col > 0 AND col IS NOT NULL" />
              <div v-else-if="rule.test === 'range'" style="display:flex;gap:4px">
                <input v-model="rule.min" placeholder="Min" style="width:80px" />
                <span style="align-self:center">–</span>
                <input v-model="rule.max" placeholder="Max" style="width:80px" />
              </div>
              <div v-else-if="rule.test === 'relationships'" style="display:flex;gap:4px">
                <input :value="(rule as any).ref_model || ''" @input="(e: Event) => (rule as any).ref_model = (e.target as HTMLInputElement).value" placeholder="ref model (vd: dim_customer)" style="flex:1" />
                <input :value="(rule as any).ref_column || ''" @input="(e: Event) => (rule as any).ref_column = (e.target as HTMLInputElement).value" placeholder="field (vd: customer_id)" style="width:120px" />
              </div>
              <span v-else class="field-hint">Không cần cấu hình thêm</span>
            </div>
            <button type="button" class="btn btn-outline btn-sm" @click="removeQualityRule(i)">✕</button>
          </div>
        </div>
        <p v-else class="empty-hint mt8">Chưa có rule nào. Nhấn "+ Thêm rule" để thêm dbt test cho cột.</p>
        <!-- dbt test YAML preview -->
        <div v-if="dataQualityRules.filter(r => r.column).length" class="yaml-preview mt8">
          <div class="yaml-preview-header">📄 Xem trước schema.yml tests</div>
          <pre class="yaml-code">{{ generatedTestYaml }}</pre>
        </div>
      </div>

      <!-- Nút tạo SQL -->
      <div class="actions-row mt12">
        <button
          type="button"
          class="btn btn-primary"
          :disabled="!canGenerateStaging"
          :title="businessPkBlockingMessage || undefined"
          @click="generate"
        >
          {{ staging.loading ? 'Đang sinh SQL…' : '⚡ Sinh SQL' }}
        </button>
        <button type="button" class="btn btn-outline" @click="resetStagingUi">Làm lại</button>
      </div>

      <p v-if="staging.error" class="error-text">⚠️ {{ staging.error }}</p>
      <div v-if="hasBatchErrors" class="card stg-step mt12">
        <div class="step-header" style="margin-bottom:6px">⚠️ Một số bảng sinh SQL lỗi</div>
        <ul class="batch-error-list">
          <li v-for="(msg, table) in staging.batchErrors" :key="table">
            <code>{{ table }}</code>: {{ msg }}
          </li>
        </ul>
      </div>

      <!-- Kết quả: SQL Preview (fallback nếu có preview nhưng không map được vào previews theo bảng) -->
      <template v-if="staging.preview && !hasPreviewEntries">
        <div class="result-header mt16">
          <h3 class="result-title">SQL đã sinh</h3>
          <div class="result-actions">
            <button type="button" class="btn-icon" title="Copy SQL" @click="copySql(staging.preview.sql)">📋 Copy</button>
            <span v-if="copyMsg" class="copy-msg">{{ copyMsg }}</span>
            <button type="button" class="btn-icon" title="Lưu vào models/ và tải file" :disabled="saveLoading" @click="saveToProject">⬇ Tải về</button>
            <button type="button" class="btn btn-primary btn-sm" :disabled="dbtRunning" @click="runDbt">
              {{ dbtRunning ? '⏳ dbt…' : '🚀 Chạy dbt' }}
            </button>
          </div>
        </div>

        <SqlPreview title="SQL Staging (full lần đầu, incremental theo cursor)">
          <pre class="code-block">{{ staging.preview.sql }}</pre>
        </SqlPreview>

        <!-- Output dbt -->
        <div v-if="dbtOutput" class="dbt-output" :class="dbtSuccess ? 'dbt-ok' : 'dbt-err'">
          <div class="dbt-output-header">
            <strong>{{ dbtSuccess ? '✅ dbt thành công' : '❌ dbt lỗi' }}</strong>
          </div>
          <pre class="dbt-log">{{ dbtOutput }}</pre>
        </div>
      </template>

      <!-- Một hoặc nhiều bảng: chính sách + chạy tất cả trong một khối (khó bỏ sót) -->
      <template v-if="hasPreviewEntries">
        <div class="run-all-toolbar card stg-step mt16" role="region" aria-label="Chạy dbt nhiều bảng và xử lý file trùng">
          <div class="run-all-toolbar-head">
            <h3 class="run-all-toolbar-title">
              {{ previewEntries.length === 1 ? 'Đã sinh 1 bảng' : `Đã sinh ${previewEntries.length} bảng` }}
            </h3>
            <button type="button" class="btn btn-primary btn-sm" :disabled="multiDbtBusy" @click="runDbtAllTables">
              {{ runAllDbtRunning ? '⏳ dbt…' : '🚀 Chạy dbt tất cả' }}
            </button>
          </div>
          <div class="run-all-policy" role="group" aria-label="Chính sách khi file model đã tồn tại">
            <div class="run-all-policy-title">Chọn cách xử lý trước khi ghi / chạy dbt</div>
            <p class="run-all-policy-hint">
              Áp dụng cho «Chạy dbt tất cả» và cho từng nút <strong>🚀 dbt</strong> trên mỗi bảng (cùng một chính sách).
            </p>
            <label class="run-all-policy-opt">
              <input v-model="runAllConflictMode" type="radio" name="staging-run-all-policy" value="overwrite_all" />
              <span><strong>Ghi đè tất cả</strong> — không hỏi, cập nhật mọi file trùng rồi chạy dbt.</span>
            </label>
            <label class="run-all-policy-opt">
              <input v-model="runAllConflictMode" type="radio" name="staging-run-all-policy" value="prompt_each" />
              <span><strong>Hỏi khi trùng</strong> — đến file nào trùng thì hỏi file đó; <em>Hủy</em> chỉ bỏ qua file hiện tại, các file sau vẫn chạy.</span>
            </label>
            <label class="run-all-policy-opt">
              <input v-model="runAllConflictMode" type="radio" name="staging-run-all-policy" value="skip_existing" />
              <span><strong>Bỏ qua file đã có</strong> — chỉ ghi + <code>dbt run</code> cho model chưa có file <code>.sql</code>.</span>
            </label>
          </div>
        </div>

        <div v-for="entry in previewEntries" :key="`stg-result-${entry.table}`" class="card stg-step mt12">
          <div class="step-header-row">
            <div class="step-header panel-title">
              {{ entry.table }} → <code>{{ stagingModelNameForTable(entry.table) }}</code>
            </div>
            <div class="result-actions">
              <button type="button" class="btn-icon" title="Copy SQL" @click="copySqlForTable(entry.table, entry.preview.sql)">📋 Copy</button>
              <span v-if="copyMsgByTable[entry.table]" class="copy-msg">{{ copyMsgByTable[entry.table] }}</span>
              <button type="button" class="btn-icon" title="Tải về" :disabled="saveLoading" @click="saveToProjectForTable(entry.table)">⬇ Tải về</button>
              <button
                type="button"
                class="btn btn-primary btn-sm"
                :disabled="multiDbtBusy || dbtRunningByTable[entry.table]"
                @click="runDbtForTable(entry.table, runAllConflictMode)"
              >
                {{ dbtRunningByTable[entry.table] ? '⏳…' : '🚀 dbt' }}
              </button>
            </div>
          </div>

          <SqlPreview :title="`SQL Staging — ${entry.table}`">
            <pre class="code-block">{{ entry.preview.sql }}</pre>
          </SqlPreview>

          <div
            v-if="dbtOutputByTable[entry.table]"
            class="dbt-output"
            :class="isPendingDbtTable(entry.table) ? 'dbt-pending' : (dbtSuccessByTable[entry.table] ? 'dbt-ok' : 'dbt-err')"
          >
            <div class="dbt-output-header">
              <strong>{{
                isPendingDbtTable(entry.table)
                  ? '⏳ Đang chờ đến lượt chạy...'
                  : (dbtSuccessByTable[entry.table] ? '✅ dbt thành công' : '❌ dbt lỗi')
              }}</strong>
            </div>
            <pre class="dbt-log">{{ dbtOutputByTable[entry.table] }}</pre>
          </div>
        </div>
      </template>
    </template>

    <div v-if="!tablesSelected" class="placeholder-hint">
      <span class="ph-icon">📥</span>
      <p>Chọn ít nhất một bảng nguồn ở bước 1 để tiếp tục.</p>
    </div>

  </div>
</template>

<style scoped>
/* —— Layout (đồng bộ Dimension) —— */
.stg-view {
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

.stg-theory {
  margin-bottom: 12px;
  padding: 12px 16px;
}
.stg-theory summary {
  cursor: pointer;
  font-size: 0.78em;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.1em;
  color: var(--c-text-muted);
  list-style: none;
}
.stg-theory summary::-webkit-details-marker {
  display: none;
}
.stg-theory summary::before {
  content: '▶ ';
  font-size: 0.65em;
  opacity: 0.7;
}
.stg-theory[open] summary::before {
  content: '▼ ';
}
.stg-theory-list {
  margin: 12px 0 4px;
  padding-left: 18px;
  color: var(--c-text-muted);
  font-size: 0.82em;
  line-height: 1.45;
}
.stg-theory-list li {
  margin: 4px 0;
}

.card {
  background: var(--c-bg, #fff);
  border: 1px solid var(--c-border);
  border-radius: 10px;
  padding: 16px 18px;
}
.stg-step .step-header,
.stg-panel .step-header {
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
.panel-title {
  text-transform: none;
  letter-spacing: 0.04em;
  font-size: 0.82em;
  font-weight: 700;
  color: var(--c-text-bold);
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
.src-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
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
.form-group {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.form-group label {
  font-size: 0.72em;
  font-weight: 600;
  color: var(--c-text-bold);
  text-transform: uppercase;
  letter-spacing: 0.05em;
}
.form-group select,
.form-group input[type='text'] {
  padding: 8px 10px;
  border: 1px solid var(--c-border);
  border-radius: 8px;
  background: var(--c-bg);
  color: var(--c-text-bold);
  font-size: 0.88em;
}
.full-width {
  width: 100%;
}
.muted-hint {
  padding-top: 4px;
}
.hint-inline {
  font-size: 0.8em;
  color: var(--c-text-muted);
  line-height: 1.4;
}
.muted {
  color: var(--c-text-muted);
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

.form-row {
  display: flex;
  gap: 16px;
  align-items: flex-end;
}
.mt8 {
  margin-top: 8px;
}
.mt12 {
  margin-top: 12px;
}
.mt16 {
  margin-top: 16px;
}
.field-hint {
  font-size: 0.72em;
  color: var(--c-text-muted);
  margin-top: 4px;
  display: block;
}
.checkbox-label {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 0.85em;
  cursor: pointer;
  flex-wrap: wrap;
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

/* Toolbar */
.tbl-toolbar { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.count-badge { font-size: .78em; color: var(--c-text-muted); background: var(--c-bg-alt); padding: 2px 8px; border-radius: 12px; }

/* Table */
.data-table { width: 100%; border-collapse: collapse; font-size: .83em; }
.data-table th { text-align: left; padding: 7px 10px; background: var(--c-bg-alt); border-bottom: 2px solid var(--c-border); font-size: .72em; text-transform: uppercase; letter-spacing: .08em; color: var(--c-text-muted); }
.data-table td { padding: 6px 10px; border-bottom: 1px solid var(--c-border); }
.data-table tr:last-child td { border-bottom: none; }
.row-system { opacity: .45; }
.data-table input[type="checkbox"] { cursor: pointer; }
.pk-inline {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
  margin: 0;
  font-size: inherit;
}
.pk-inline input { margin: 0; cursor: pointer; }

/* Tag input */
.tag-input { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.tag { display: inline-flex; align-items: center; gap: 4px; padding: 2px 8px; background: var(--c-bg-alt); border: 1px solid var(--c-border); border-radius: 12px; font-size: .78em; }
.tag-remove { background: none; border: none; color: var(--c-text-muted); font-size: .9em; line-height: 1; padding: 0; cursor: pointer; }

/* Actions */
.actions-row { display: flex; gap: 8px; align-items: center; }
.error-text { color: var(--c-danger); margin-top: 10px; font-size: .85em; }
.batch-error-list { margin: 0; padding-left: 18px; font-size: .82em; color: var(--c-danger); }
.batch-error-list li { margin: 4px 0; }

/* Result header */
.result-header { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; margin-bottom: 8px; }
.result-title { font-size: .9em; font-weight: 600; color: var(--c-success); margin: 0; }
.result-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.run-all-toolbar {
  border-left: 4px solid var(--c-primary);
  padding: 14px 16px;
}
.run-all-toolbar-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 4px;
}
.run-all-toolbar-title {
  margin: 0;
  font-size: 1.02em;
  font-weight: 600;
  color: var(--c-text-bold);
}
.run-all-toolbar .run-all-policy {
  padding: 12px 0 0;
  margin-top: 10px;
  border-top: 1px solid var(--c-border);
  font-size: 0.82em;
  line-height: 1.45;
}
.run-all-policy { padding: 10px 12px; font-size: 0.82em; line-height: 1.45; }
.run-all-policy-title { font-weight: 600; margin-bottom: 8px; color: var(--c-text-bold); }
.run-all-policy-opt { display: flex; gap: 8px; align-items: flex-start; margin-bottom: 6px; cursor: pointer; }
.run-all-policy-opt:last-child { margin-bottom: 0; }
.run-all-policy-opt input { margin-top: 3px; flex-shrink: 0; }
.run-all-policy-hint { margin: 0 0 10px; font-size: .8em; color: var(--c-text-muted); line-height: 1.4; }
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

/* dbt output */
.dbt-output { margin-top: 12px; border-radius: 6px; overflow: hidden; }
.dbt-output-header { padding: 8px 12px; font-size: .8em; }
.dbt-ok .dbt-output-header { background: rgba(73,191,157,.1); color: var(--c-success); }
.dbt-err .dbt-output-header { background: rgba(255, 193, 7, 0.14); color: #8a6d00; }
.dbt-pending .dbt-output-header { background: rgba(255, 193, 7, 0.14); color: #8a6d00; }
.dbt-log { background: #1a1d23; color: #d4d4d4; padding: 12px 14px; font-size: .78em; line-height: 1.5; white-space: pre-wrap; word-break: break-all; max-height: 320px; overflow-y: auto; margin: 0; }

/* Loading */
.loading-card { display: flex; align-items: center; gap: 8px; color: var(--c-text-muted); font-size: .85em; padding: 16px; }
.spinner { font-size: 1.1em; }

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

/* dbt controls */
.dbt-controls {
  display: flex;
  gap: 0.5rem;
  align-items: center;
}
.dbt-mode-select {
  padding: 0.25rem 0.5rem;
  border: 1px solid var(--c-border);
  border-radius: 4px;
  background: var(--c-bg);
  color: var(--c-text);
  font-size: 0.9em;
}

/* Result tabs */
.result-tabs {
  display: flex;
  gap: 0.5rem;
  margin: 1rem 0;
}
.tab-btn {
  padding: 0.5rem 1rem;
  border: 1px solid var(--c-border);
  background: var(--c-bg-secondary);
  color: var(--c-text);
  border-radius: 4px;
  cursor: pointer;
  transition: all 0.2s;
}
.tab-btn:hover {
  background: var(--c-bg-hover);
}
.tab-btn.active {
  background: var(--c-primary);
  color: white;
  border-color: var(--c-primary);
}

/* Debug console */
.debug-console {
  margin-top: 1rem;
}
.debug-console h4 {
  margin-bottom: 1rem;
  color: var(--c-text);
}
.debug-info {
  display: grid;
  gap: 1rem;
}
.debug-section {
  border: 1px solid var(--c-border);
  border-radius: 8px;
  padding: 1rem;
  background: var(--c-bg-secondary);
}
.debug-section h5 {
  margin: 0 0 0.5rem 0;
  color: var(--c-text);
  font-size: 1em;
}
.debug-json {
  background: var(--c-bg);
  border: 1px solid var(--c-border);
  border-radius: 4px;
  padding: 0.5rem;
  font-size: 0.85em;
  overflow-x: auto;
  white-space: pre-wrap;
  word-break: break-all;
}

/* Step header row */
.step-header-row { display: flex; align-items: center; justify-content: space-between; margin-bottom: .9em; }

/* Quality Rules */
.quality-rules-table { border: 1px solid var(--c-border); border-radius: 6px; overflow: hidden; }
.qr-header { display: grid; grid-template-columns: 1.2fr 1fr 1.5fr 32px; gap: 8px; padding: 6px 10px; background: var(--c-bg-alt); font-size: .72em; font-weight: 700; text-transform: uppercase; letter-spacing: .08em; color: var(--c-text-muted); }
.qr-row { display: grid; grid-template-columns: 1.2fr 1fr 1.5fr 32px; gap: 8px; padding: 8px 10px; border-top: 1px solid var(--c-border); align-items: center; }
.qr-row select, .qr-row input { padding: 5px 8px; border: 1px solid var(--c-border); border-radius: 4px; font-size: .82em; background: var(--c-bg); }
.qr-config { display: flex; align-items: center; }
.qr-config input { width: 100%; }

/* YAML preview */
.yaml-preview { border: 1px solid var(--c-border); border-radius: 6px; overflow: hidden; }
.yaml-preview-header { padding: 6px 10px; background: var(--c-bg-alt); font-size: .78em; font-weight: 600; color: var(--c-text-muted); }
.yaml-code { background: #1a1d23; color: #a8cc8c; padding: 10px 14px; font-size: .78em; line-height: 1.6; white-space: pre; overflow-x: auto; margin: 0; max-height: 200px; overflow-y: auto; }

/* Freshness form */
.freshness-form input[type="number"] { padding: 7px 10px; border: 1px solid var(--c-border); border-radius: 6px; background: var(--c-bg); color: var(--c-text-bold); font-size: .85em; }

/* Empty hint */
.empty-hint { font-size: .82em; color: var(--c-text-muted); margin: 0; }
/* Quick actions */
.quick-actions { display: flex; gap: 8px; flex-wrap: wrap; }
/* Drift */
.drift-list { display: flex; flex-direction: column; gap: 8px; }
.drift-item { border: 1px solid var(--c-border); border-radius: 6px; padding: 8px 10px; background: var(--c-bg-alt); }
.drift-row { margin-top: 4px; font-size: .78em; color: var(--c-text-muted); }
/* Preview controls */
.preview-controls { border: 1px solid var(--c-border); border-radius: 6px; padding: 8px; background: var(--c-bg-alt); }
.preview-controls-row { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.preview-input,
.preview-select { padding: 6px 8px; border: 1px solid var(--c-border); border-radius: 4px; background: var(--c-bg); color: var(--c-text); font-size: .78em; }
.preview-input { min-width: 160px; }
.preview-select.narrow { min-width: 70px; }
.preview-columns-picker summary { cursor: pointer; font-size: .78em; color: var(--c-text-muted); font-weight: 600; }
.preview-columns-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 6px; }
.preview-col-item { display: flex; align-items: center; gap: 6px; font-size: .76em; color: var(--c-text); }
.preview-footer { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
.preview-pager { display: flex; gap: 6px; }
/* Data preview table */
.preview-table-wrap { overflow-x: auto; max-height: 55vh; overflow-y: auto; position: relative; }
.preview-table { width: 100%; border-collapse: separate; border-spacing: 0; font-size: .78em; white-space: nowrap; }
.preview-table thead th { background: var(--c-bg-alt); padding: 5px 10px; border: 1px solid var(--c-border); font-weight: 700; font-size: .7em; text-transform: uppercase; letter-spacing: .07em; position: sticky; top: 0; z-index: 5; box-shadow: 0 1px 0 var(--c-border); }
.preview-table td { padding: 4px 10px; border: 1px solid var(--c-border); max-width: 200px; overflow: hidden; text-overflow: ellipsis; }
.null-cell { color: var(--c-text-muted); font-style: italic; }
/* Profile table */
.profile-table-wrap { overflow-x: auto; }
.profile-table { width: 100%; border-collapse: collapse; font-size: .8em; }
.profile-table th { background: var(--c-bg-alt); padding: 6px 10px; border-bottom: 2px solid var(--c-border); font-size: .72em; text-transform: uppercase; letter-spacing: .07em; color: var(--c-text-muted); text-align: left; }
.profile-table td { padding: 5px 10px; border-bottom: 1px solid var(--c-border); }
.col-name-cell { font-weight: 600; font-family: monospace; font-size: .85em; }
.type-cell { font-family: monospace; font-size: .78em; color: var(--c-text-muted); }
.null-badge { display: inline-block; padding: 1px 6px; border-radius: 10px; font-size: .75em; font-weight: 700; }
.null-badge.high { background: #fce4ec; color: #b71c1c; }
.null-badge.mid { background: #fff8e1; color: #e65100; }
.null-badge.low { background: #e8f5e9; color: #2e7d32; }
.sample-cell { display: flex; flex-wrap: wrap; gap: 3px; }
.sample-tag { background: var(--c-bg-alt); border: 1px solid var(--c-border); padding: 1px 5px; border-radius: 4px; font-size: .72em; max-width: 120px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
/* Modal */
.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,.45); z-index: 9000; display: flex; align-items: center; justify-content: center; }
.modal-card { background: var(--c-bg-card); border: 1px solid var(--c-border); border-radius: 10px; width: min(640px, 95vw); max-height: 85vh; display: flex; flex-direction: column; box-shadow: 0 8px 32px rgba(0,0,0,.2); }
.modal-header { display: flex; align-items: center; justify-content: space-between; padding: 14px 16px; border-bottom: 1px solid var(--c-border); font-weight: 700; font-size: .9em; }
.modal-body { padding: 16px; overflow-y: auto; flex: 1; }
.modal-footer { padding: 12px 16px; border-top: 1px solid var(--c-border); display: flex; gap: 8px; justify-content: flex-end; }
/* CASE builder */
.case-row { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
.case-label { font-size: .72em; font-weight: 700; color: var(--c-text-muted); text-transform: uppercase; min-width: 36px; }
.case-input { flex: 1; background: var(--c-bg); border: 1px solid var(--c-border); border-radius: 4px; padding: 5px 8px; font-size: .85em; color: var(--c-text); font-family: monospace; }
.case-preview { border: 1px solid var(--c-border); border-radius: 6px; overflow: hidden; }

.stg-naming-hint {
  font-size: 0.82em;
  color: var(--c-text-muted);
  margin: 0 0 12px;
  padding: 10px 12px;
  border: 1px solid var(--c-border);
  border-radius: 8px;
  background: var(--c-bg-alt);
  line-height: 1.45;
}
</style>
