<script setup lang="ts">
defineOptions({ name: 'DimensionView' })
import { onMounted, ref, watch, computed } from 'vue'
import { useRouter } from 'vue-router'
import { useDbStore } from '@/stores/db'
import { useDimensionStore } from '@/stores/dimension'
import { useConnectionStore } from '@/stores/connection'
import type { ColumnInfo } from '@/types'
import SqlPreview from '@/components/common/SqlPreview.vue'
import ValidationResults from '@/components/common/ValidationResults.vue'
import JoinBuilder from '@/components/common/JoinBuilder.vue'
import ColumnPicker from '@/components/common/ColumnPicker.vue'
import SchemaSelector from '@/components/common/SchemaSelector.vue'
import HelpTooltip from '@/components/common/HelpTooltip.vue'
import { fetchTablePK } from '@/api'
import { dbtPersistRun } from '@/utils/dbtPersistRun'
import {
  pickAirbyteStagingChangeTimestamp,
  computeHashDiffColumns,
} from '@/utils/airbyteStagingDimRules'
import { normalizeDbtModelName, ensureDbtModelPrefix, dbtModelNameFromFirstTable } from '@/utils/modelNaming'

const router = useRouter()
const db = useDbStore()
const dim = useDimensionStore()
const conn = useConnectionStore()

const scdValidation = computed(() => {
  if (dimType.value !== 'standard') return null
  if (!dim.config.change_timestamp_column)
    return { status: 'error' as const, msg: 'Chưa xác định được cột Change Timestamp từ schema staging.' }
  if (missingRequiredTrackingColumns.value.length)
    return {
      status: 'error' as const,
      msg: `Thiếu cột bắt buộc cho SCD2: ${missingRequiredTrackingColumns.value.join(', ')}.`,
    }
  if (!dim.config.hash_columns?.length)
    return { status: 'warn' as const, msg: 'Không có cột nghiệp vụ nào trong hash diff (chỉ toàn cột CDC/ETL?). Thêm cột đầu ra nghiệp vụ.' }
  return { status: 'ok' as const, msg: 'Theo dõi SCD2 (Airbyte → staging → dim) đã áp dụng.' }
})

const dimType = ref<'standard' | 'date'>('standard')
const allColumns = ref<ColumnInfo[]>([])
const selectedColNames = ref<string[]>([])
/** Theo dõi tập bảng nguồn — đổi bảng / đổi lô → xóa preview & cấu hình phụ thuộc bảng cũ */
const prevDimensionSourceSig = ref<string | null>(null)
/** Tránh lần watch async cũ ghi đè sau khi user đã đổi bảng */
const dimensionSourceLoadSeq = ref(0)

const prevDimSuggestedName = ref('')

function applyDimSuggestedNameFromTable() {
  const first =
    dim.config.source_tables.map((t) => (t ?? '').trim()).filter(Boolean)[0] || ''
  const s = dbtModelNameFromFirstTable('dim_', first)
  dim.config.name = s
  prevDimSuggestedName.value = s
}

/** Standard luôn SCD2 → chỉ incremental; Date chỉ table/view */
const allowedMaterializations = computed<Array<'table' | 'view' | 'incremental'>>(() => {
  if (dimType.value !== 'standard') return ['table', 'view']
  return ['incremental']
})

watch(dimType, () => {
  const allowed = allowedMaterializations.value
  const current = dim.config.materialization ?? 'table'
  if (!allowed.includes(current)) {
    dim.config.materialization = allowed[0] ?? 'table'
  }
}, { immediate: true })

const dbtRunning = ref(false)
const dbtOutput = ref('')
const dbtSuccess = ref<boolean | null>(null)
const copyMsg = ref('')

const schemaConfig = ref({ source: conn.currentSourceSchema || '', target: conn.currentSchema || '' })

const yearOptions = computed(() => {
  const start = 2010
  const end = 2040
  return Array.from({ length: end - start + 1 }, (_, i) => start + i)
})

const dimModelName = computed(() => {
  const raw = (dim.config.name || '').trim()
  if (!raw) return ''
  return dimType.value === 'standard'
    ? ensureDbtModelPrefix('dim_', raw)
    : normalizeDbtModelName(raw)
})

function normalizeDimModelNameOnBlur() {
  const normalized = dimModelName.value
  if (normalized && normalized !== dim.config.name) {
    dim.config.name = normalized
  }
}

const activeSourceTables = computed(() =>
  dim.config.source_tables.map(t => (t ?? '').trim()).filter(Boolean)
)

const hasMultipleSources = computed(() => activeSourceTables.value.length > 1)
const requiredTrackingCandidates = ['is_deleted', 'deleted_at']
const availableColumnByLower = computed(() => {
  const m = new Map<string, string>()
  for (const c of allColumns.value) {
    if (!m.has(c.name.toLowerCase())) m.set(c.name.toLowerCase(), c.name)
  }
  return m
})
const requiredTrackingColumns = computed(() =>
  requiredTrackingCandidates
    .map((n) => availableColumnByLower.value.get(n))
    .filter((v): v is string => Boolean(v)),
)
const requiredDimOutputColumns = computed(() => {
  if (dimType.value !== 'standard') return []
  const required = new Set<string>()
  for (const nk of dim.config.natural_keys || []) {
    const matched = availableColumnByLower.value.get(String(nk).toLowerCase()) || nk
    if (matched) required.add(matched)
  }
  if (dim.config.change_timestamp_column) {
    const ts = availableColumnByLower.value.get(dim.config.change_timestamp_column.toLowerCase()) || dim.config.change_timestamp_column
    if (ts) required.add(ts)
  }
  for (const c of requiredTrackingColumns.value) required.add(c)
  return Array.from(required)
})
const missingRequiredTrackingColumns = computed(() =>
  requiredDimOutputColumns.value.filter((name) => !selectedColNames.value.includes(name)),
)

/** Số bước hiển thị cho Standard (JOIN chỉ khi đa bảng) */
const stepJoin = computed(() => (hasMultipleSources.value ? 4 : null))
const stepOutput = computed(() => (hasMultipleSources.value ? 5 : 4))

onMounted(() => {
  db.loadTables('dimension')
  if (dim.config.source_tables.length === 0) dim.config.source_tables.push('')
  const ctxCfg = conn.configByContext?.['dimension']
  schemaConfig.value = {
    source: ctxCfg?.source_schema || conn.currentSourceSchema || '',
    target: ctxCfg?.schema || conn.currentSchema || '',
  }
  if (dimType.value === 'standard') {
    dim.config.scd_type = 2
    dim.config.surrogate_key_strategy = 'hash'
  }
})

watch(dimType, (next) => {
  dbtOutput.value = ''
  dbtSuccess.value = null
  copyMsg.value = ''
  prevDimSuggestedName.value = ''
  dim.reset()
  if (next === 'standard') {
    if (dim.config.source_tables.length === 0) dim.config.source_tables.push('')
    dim.config.scd_type = 2
    dim.config.surrogate_key_strategy = 'hash'
  } else if (next === 'date') {
    if (!dim.config.name) dim.config.name = 'dim_date'
    if (!dim.config.date_start_year) dim.config.date_start_year = 2020
    if (!dim.config.date_end_year) dim.config.date_end_year = 2030
    if (!dim.config.date_locale) dim.config.date_locale = 'vi'
  }
  allColumns.value = []
  selectedColNames.value = []
}, { flush: 'sync' })

const tablesSelected = computed(() =>
  dim.config.source_tables.some(t => t && t.trim() !== ''),
)

watch(() => dim.config.source_tables, async (tables) => {
  const loadSeq = ++dimensionSourceLoadSeq.value

  const seen = new Set<string>()
  const deduped = tables.map((name) => {
    const n = (name ?? '').trim()
    if (!n) return ''
    if (seen.has(n)) return ''
    seen.add(n)
    return n
  })
  if (deduped.some((v, idx) => v !== (dim.config.source_tables[idx] ?? ''))) {
    dim.config.source_tables = deduped
  }

  const activeTables = deduped.filter(Boolean)
  const sig = activeTables.join('|')
  const sourceSetChanged = prevDimensionSourceSig.value !== null && prevDimensionSourceSig.value !== sig
  if (sourceSetChanged) {
    dim.preview = null
    selectedColNames.value = []
    dim.config.natural_key = ''
    dim.config.natural_keys = []
    dim.config.join_columns = []
    dim.config.join_conditions = []
    dim.config.selected_columns = []
  }
  prevDimensionSourceSig.value = sig

  const firstTable = activeTables[0]
  if (dimType.value === 'standard') {
    const suggested = dbtModelNameFromFirstTable('dim_', firstTable || '')
    const cur = (dim.config.name || '').trim()
    if (!cur || cur === prevDimSuggestedName.value) {
      dim.config.name = suggested
    }
    prevDimSuggestedName.value = suggested
  }

  const cols: ColumnInfo[] = []
  for (const t of activeTables) {
    const tCols = await db.loadSchema(t, 'dimension')
    if (loadSeq !== dimensionSourceLoadSeq.value) return
    cols.push(...tCols.map(c => ({ ...c, table: activeTables.length > 1 ? t : undefined })))
  }
  if (loadSeq !== dimensionSourceLoadSeq.value) return

  const seenCols = new Set<string>()
  allColumns.value = cols.filter(c => { if (seenCols.has(c.name)) return false; seenCols.add(c.name); return true })
  dbtOutput.value = ''
  dbtSuccess.value = null

  if (dimType.value === 'standard' && firstTable && !dim.config.natural_key) {
    const pkRes = await fetchTablePK(firstTable, 'dimension').catch(() => ({ data: { pk_columns: [] as string[] } }))
    if (loadSeq !== dimensionSourceLoadSeq.value) return
    const pks = pkRes.data.pk_columns ?? []
    if (pks.length) {
      dim.config.natural_keys = [...pks]
      dim.config.natural_key = pks[0] ?? ''
    }
  }
  if (loadSeq !== dimensionSourceLoadSeq.value) return

  if (allColumns.value.length) {
    dim.config.change_timestamp_column = pickAirbyteStagingChangeTimestamp(allColumns.value)
  } else {
    dim.config.change_timestamp_column = ''
  }
}, { deep: true })

watch(() => db.tables, (tables) => {
  const valid = new Set((tables || []).map((t) => (t ?? '').trim()))
  let sourceChanged = false
  const nextSources = dim.config.source_tables.map((t) => {
    const name = (t || '').trim()
    if (!name) return ''
    if (valid.has(name)) return name
    sourceChanged = true
    return ''
  })
  if (sourceChanged) {
    dim.config.source_tables = nextSources.length ? nextSources : ['']
  }
}, { deep: true })

watch(selectedColNames, (names) => {
  dim.config.selected_columns = names.map(n => {
    const srcTable = dim.config.source_tables.find(t => {
      const cacheKey = `dimension:${t}`
      const cached = db.schemaCache[cacheKey]
      return cached?.some(c => c.name === n)
    }) || dim.config.source_tables[0] || ''
    return { name: n, table: srcTable }
  })
}, { deep: true })

watch(
  [dimType, requiredDimOutputColumns],
  () => {
    if (dimType.value !== 'standard') return
    if (!requiredDimOutputColumns.value.length) return
    const merged = [...selectedColNames.value]
    let changed = false
    for (const col of requiredDimOutputColumns.value) {
      if (!merged.includes(col)) {
        merged.push(col)
        changed = true
      }
    }
    if (changed) selectedColNames.value = merged
  },
  { immediate: true, deep: true },
)

function onDimensionColumnsUpdate(next: string[]) {
  const merged = new Set<string>(next)
  for (const col of requiredDimOutputColumns.value) merged.add(col)
  selectedColNames.value = Array.from(merged)
}

/** Hash diff: luôn đồng bộ theo quy tắc staging (Airbyte CDC) */
watch(
  [selectedColNames, () => dim.config.natural_keys, () => dim.config.natural_key, () => dim.config.change_timestamp_column, dimType],
  () => {
    if (dimType.value !== 'standard') return
    dim.config.hash_columns = computeHashDiffColumns(
      [...selectedColNames.value],
      (dim.config.natural_keys && dim.config.natural_keys.length > 0
        ? dim.config.natural_keys
        : dim.config.natural_key || ''),
      dim.config.change_timestamp_column || '',
    )
  },
  { deep: true, immediate: true },
)

watch(
  () => dim.config.natural_keys,
  (keys) => {
    const cleaned = (keys || []).map(k => (k || '').trim()).filter(Boolean)
    if (cleaned.length !== (keys || []).length) {
      dim.config.natural_keys = cleaned
      return
    }
    dim.config.natural_key = cleaned[0] || ''
  },
  { deep: true, immediate: true },
)

// Model name prefix normalization runs on blur & submit (not mid-keystroke) to prevent `dim_dim_*` double-prefixing.

const changeTsMeta = computed(() =>
  allColumns.value.find(c => c.name === dim.config.change_timestamp_column),
)

const multiSourceJoinRequired = computed(() => {
  const tables = dim.config.source_tables.filter((t: string) => t && String(t).trim())
  if (tables.length <= 1) return false
  const jc = dim.config.join_conditions || []
  const jcols = dim.config.join_columns || []
  if (jcols.length > 0) return false
  const hasValid = jc.some((c: any) => {
    const conds = c?.conditions
    if (Array.isArray(conds)) {
      return conds.some((sc: any) =>
        (sc?.type === 'column' && sc?.left_column && sc?.right_column) ||
        (sc?.type === 'constant' && sc?.table && sc?.column && sc?.value != null),
      )
    }
    return !!(c?.left_column && c?.right_column)
  })
  return !hasValid
})

function addSource() {
  dim.config.source_tables.push('')
}

function removeSource(i: number) {
  dim.config.source_tables.splice(i, 1)
}

function availableTablesForDimensionRow(index: number) {
  const usedElsewhere = dim.config.source_tables
    .map((t, i) => (i === index ? '' : (t ?? '').trim()))
    .filter(Boolean)
  const usedSet = new Set(usedElsewhere)
  return (db.tables || []).filter((t) => {
    const name = (t ?? '').trim()
    return name && !usedSet.has(name)
  })
}

async function generate() {
  normalizeDimModelNameOnBlur()
  dbtOutput.value = ''
  dbtSuccess.value = null
  await dim.generate(dimType.value)
}

async function copySql(sql: string) {
  try {
    await navigator.clipboard.writeText(sql)
    copyMsg.value = '✓ Đã copy!'
    setTimeout(() => { copyMsg.value = '' }, 2000)
  } catch {
    copyMsg.value = '✗ Không copy được'
  }
}

function downloadSql(sql: string, name: string) {
  const blob = new Blob([sql], { type: 'text/plain' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url; a.download = name; a.click()
  URL.revokeObjectURL(url)
}

const saveLoading = ref(false)
async function saveToProject() {
  if (!dimModelName.value) return
  // Always regenerate SQL right before saving, so template fixes
  // (e.g. incremental_strategy support) are applied even if user
  // hasn't clicked "Sinh SQL" again.
  await dim.generate(dimType.value)
  if (!dim.preview?.sql) return
  saveLoading.value = true
  try {
    await dbtPersistRun({
      kind: 'dimension',
      name: dimModelName.value,
      sql: dim.preview.sql,
      ...(schemaConfig.value.target && { schema: schemaConfig.value.target }),
      ...(schemaConfig.value.source && { source_schema: schemaConfig.value.source }),
    })
    downloadSql(dim.preview.sql, `${dim.config.name || 'dim'}.sql`)
  } catch (e: any) {
    copyMsg.value = '✗ Lưu lỗi: ' + (e.message || '')
    setTimeout(() => { copyMsg.value = '' }, 3000)
  } finally {
    saveLoading.value = false
  }
}

async function runDbt() {
  if (!dimModelName.value) return
  // Always regenerate SQL right before running dbt, so template fixes
  // are applied even if user hasn't clicked "Sinh SQL" again.
  await dim.generate(dimType.value)
  if (!dim.preview?.sql) return
  dbtRunning.value = true
  dbtOutput.value = ''
  dbtSuccess.value = null
  try {
    const data = await dbtPersistRun({
      kind: 'dimension',
      name: dimModelName.value,
      sql: dim.preview.sql,
      ...(schemaConfig.value.target && { schema: schemaConfig.value.target }),
      ...(schemaConfig.value.source && { source_schema: schemaConfig.value.source }),
    })
    dbtSuccess.value = data.success === true
    const batchLine = data.batch_id ? `\n[batch_id: ${data.batch_id}]` : ''
    dbtOutput.value = [data.stdout, data.stderr].filter(Boolean).join('\n').trim() + batchLine ||
      (data.success ? `✓ dbt run thành công!${batchLine}` : `✗ dbt run thất bại.${batchLine}`)
  } catch (e: any) {
    dbtSuccess.value = false
    dbtOutput.value = e.message
  } finally {
    dbtRunning.value = false
  }
}

function resetStandardLocal() {
  prevDimSuggestedName.value = ''
  dim.reset()
  allColumns.value = []
  selectedColNames.value = []
  if (dim.config.source_tables.length === 0) dim.config.source_tables.push('')
  dim.config.natural_keys = []
  dim.config.scd_type = 2
  dim.config.surrogate_key_strategy = 'hash'
}
</script>

<template>
  <div class="dim-view">
    <header class="page-hdr">
      <div>
        <h1>Dimension Builder</h1>
        <p>Standard (SCD2 + hash surrogate) và Date dimension — staging Airbyte → dim.</p>
      </div>
    </header>

    <div v-if="!conn.connected" class="alert-warn">
      ⚠️ Chưa kết nối database.
      <button type="button" class="link-btn" @click="router.push('/')">Kết nối ngay →</button>
    </div>

    <SchemaSelector v-model="schemaConfig" context="dimension" />

    <!-- Bước 1: loại dimension — chọn dạng thẻ -->
    <section class="card dim-step" aria-labelledby="dim-step-type">
      <div class="step-header" id="dim-step-type">
        <span class="step-num">1</span>
        <span>Loại Dimension</span>
      </div>
      <div class="type-cards type-cards-2" role="radiogroup" aria-label="Loại dimension">
        <button
          type="button"
          class="type-card"
          :class="{ active: dimType === 'standard' }"
          @click="dimType = 'standard'"
        >
          <span class="type-card-title">Standard</span>
          <span class="type-card-desc">SCD2 incremental, surrogate hash</span>
        </button>
        <button
          type="button"
          class="type-card"
          :class="{ active: dimType === 'date' }"
          @click="dimType = 'date'"
        >
          <span class="type-card-title">Date</span>
          <span class="type-card-desc">Sinh sẵn theo khoảng năm</span>
        </button>
    </div>
    </section>

    <!-- ═══ Standard ═══ -->
    <template v-if="dimType === 'standard'">
      <section class="card dim-step mt12" aria-labelledby="dim-step-src">
        <div class="step-header" id="dim-step-src">
          <span class="step-num">2</span>
          <span>Chọn bảng nguồn</span>
          <span class="step-note">Ít nhất 1 bảng</span>
        </div>

        <div v-if="hasMultipleSources" class="multi-table-banner">
          <strong>Entity assembly</strong>
          <span v-for="(t, i) in activeSourceTables" :key="i" class="table-chip">{{ t }}</span>
          <span class="muted">— cấu hình JOIN ở bước {{ stepJoin }}</span>
        </div>

        <div class="source-list">
          <div v-for="(_, i) in dim.config.source_tables" :key="i" class="source-row">
            <span v-if="dim.config.source_tables.length > 1" class="row-label">#{{ i + 1 }}</span>
            <select v-model="dim.config.source_tables[i]" class="source-select">
            <option value="">-- Chọn bảng --</option>
            <option v-for="t in availableTablesForDimensionRow(i)" :key="t" :value="t">{{ t }}</option>
          </select>
          <button
            v-if="dim.config.source_tables.length > 1"
              type="button"
              class="btn btn-outline btn-sm icon-only"
              title="Xóa dòng"
            @click="removeSource(i)"
            >
              ✕
        </button>
        </div>
      </div>
        <button type="button" class="btn btn-outline btn-sm mt8" @click="addSource">
          + Thêm bảng nguồn
        </button>
      </section>

      <template v-if="tablesSelected">
        <!-- Bước 3: model -->
        <section class="card dim-step mt12" aria-labelledby="dim-step-model">
          <div class="step-header" id="dim-step-model">
            <span class="step-num">3</span>
            <span>Thông tin model</span>
          </div>

          <div class="model-grid">
            <div class="form-group span-2">
              <label for="dim-model-name">
                Tên model dbt
                <HelpTooltip
                  text="Tên file models/dimensions/<tên>.sql = tên model dbt; tên bảng trong DB mặc định trùng tên (trừ khi có alias trong SQL). Tiền tố dim_. Có thể sửa tay; đổi bảng nguồn sẽ tự cập nhật nếu chưa tách khỏi gợi ý."
                />
              </label>
              <div class="model-name-row">
                <input
                  id="dim-model-name"
                  name="dim_model_name"
                  v-model="dim.config.name"
                  class="model-name-editable"
                  placeholder="dim_..."
                  autocomplete="off"
                  spellcheck="false"
                  @blur="normalizeDimModelNameOnBlur"
                />
                <button type="button" class="btn btn-outline btn-sm" @click="applyDimSuggestedNameFromTable">
                  Cập nhật theo bảng đầu
                </button>
              </div>
            </div>
            <div class="form-group span-2 locked-row">
              <span class="locked-label">SCD</span>
              <span class="locked-value">SCD2 — effective_date, expiry_date, is_current, row_version <HelpTooltip text="Luôn incremental để giữ lịch sử." /></span>
            </div>
            <div class="form-group span-2 locked-row">
              <span class="locked-label">Surrogate</span>
              <span class="locked-value">Hash (dbt_utils.generate_surrogate_key)</span>
          </div>
            <div class="form-group span-2 locked-row">
              <span class="locked-label">Materialization</span>
              <span class="locked-value">Incremental <HelpTooltip text="Bắt buộc với SCD2 để merge và giữ lịch sử." /></span>
          </div>
            <div class="form-group span-2">
              <label>Natural keys (hỗ trợ composite) <HelpTooltip text="Cho phép 1 hoặc nhiều NK, ví dụ (userId, phongId)." /></label>
              <div class="tag-input">
                <span v-for="(nk, i) in (dim.config.natural_keys || [])" :key="`nk-${nk}-${i}`" class="tag">
                  {{ nk }}
                  <button type="button" class="tag-remove" @click="(dim.config.natural_keys || []).splice(i, 1)">×</button>
                </span>
                <select
                  @change="(e: Event) => { const v = (e.target as HTMLSelectElement).value; if (v) { if (!dim.config.natural_keys) dim.config.natural_keys = []; if (!dim.config.natural_keys.includes(v)) dim.config.natural_keys.push(v) } (e.target as HTMLSelectElement).value = '' }"
                >
                  <option value="">+ Thêm NK</option>
                  <option v-for="col in allColumns.filter(c => !(dim.config.natural_keys || []).includes(c.name))" :key="col.name" :value="col.name">
                    {{ col.name }}{{ col.is_primary ? ' 🔑' : '' }}
                  </option>
                </select>
              </div>
            </div>
            <label class="checkbox-label span-2 audit-check">
            <input type="checkbox" v-model="dim.config.audit_columns" />
            Thêm cột kiểm toán (created_at, updated_at)
          </label>
        </div>
        </section>

        <!-- JOIN -->
        <section
          v-if="hasMultipleSources"
          class="card dim-step mt12"
          aria-labelledby="dim-step-join"
        >
          <div class="step-header" id="dim-step-join">
            <span class="step-num">4</span>
            <span>Điều kiện JOIN</span>
            <span class="badge-req">Bắt buộc</span>
          </div>
          <div v-if="multiSourceJoinRequired" class="join-required-banner">
            Cần ít nhất một điều kiện nối giữa các bảng.
          </div>
          <JoinBuilder
            :joins="dim.config.join_conditions"
            :tables="activeSourceTables"
            context="dimension"
            @update:joins="dim.config.join_conditions = $event"
          />
        </section>

        <!-- Bước 4/5: cột đầu ra + SCD2 cùng khối -->
        <section
          v-if="allColumns.length"
          class="card dim-step mt12"
          aria-labelledby="dim-step-out"
        >
          <div class="step-header" id="dim-step-out">
            <span class="step-num">{{ stepOutput }}</span>
            <span>Cột đầu ra &amp; theo dõi thay đổi</span>
        </div>

          <div class="subsection">
            <h3 class="subsection-title">Cột trong bảng dimension</h3>
          <ColumnPicker
            :columns="allColumns"
            :selected="selectedColNames"
            :locked-selected="requiredDimOutputColumns"
              label="Chọn cột đưa vào dim"
            @update:selected="onDimensionColumnsUpdate"
          />
        </div>

          <div class="subsection scd2-block">
            <h3 class="subsection-title">
              Theo dõi thay đổi (tự chọn theo staging CDC)
              <HelpTooltip text="Ưu tiên cdc_updated_at → modifiedDate/updated_at → _airbyte_* → create*. Hash diff = cột đầu ra trừ NK, timestamp và mọi cột _ab_*, _airbyte_*, cdc_*, etl_batch_id, is_deleted, deleted_at." />
            </h3>
          <p v-if="requiredDimOutputColumns.length" class="field-hint">
            Cột bắt buộc cho SCD2 được tự động giữ trong output:
            <code>{{ requiredDimOutputColumns.join(', ') }}</code>
          </p>
          <div v-if="scdValidation" class="scd-validation-banner" :class="`scd-val-${scdValidation.status}`">
            <span v-if="scdValidation.status === 'error'">❌</span>
            <span v-else-if="scdValidation.status === 'warn'">⚠️</span>
            <span v-else>✅</span>
            {{ scdValidation.msg }}
          </div>
            <dl class="auto-rules-readonly">
              <div class="auto-rule-row">
                <dt>Change timestamp</dt>
                <dd>
                  <code v-if="dim.config.change_timestamp_column">{{ dim.config.change_timestamp_column }}</code>
                  <span v-else class="muted">—</span>
                  <span v-if="changeTsMeta" class="muted type-hint">({{ changeTsMeta.type }})</span>
                </dd>
          </div>
              <div class="auto-rule-row">
                <dt>Hash diff</dt>
                <dd>
                  <code v-if="(dim.config.hash_columns || []).length" class="hash-line">{{ (dim.config.hash_columns || []).join(', ') }}</code>
                  <span v-else class="muted">—</span>
                </dd>
            </div>
            </dl>
          </div>
        </section>

        <div class="actions-row mt12">
          <button
            type="button"
            class="btn btn-primary"
            :disabled="!dim.config.name || !(dim.config.natural_keys && dim.config.natural_keys.length) || multiSourceJoinRequired || dim.loading || scdValidation?.status === 'error'"
            @click="generate"
          >
            {{ dim.loading ? 'Đang sinh SQL…' : '⚡ Sinh SQL' }}
          </button>
          <button type="button" class="btn btn-outline" @click="resetStandardLocal">Làm lại</button>
        </div>

        <p v-if="dim.error" class="error-text">⚠️ {{ dim.error }}</p>

        <template v-if="dim.preview">
          <ValidationResults :items="dim.preview.validation" />
          <div class="result-header mt12">
            <h3 class="result-title">SQL đã sinh</h3>
            <div class="result-actions">
              <button type="button" class="btn-icon" @click="copySql(dim.preview.sql)">📋 Copy</button>
              <span v-if="copyMsg" class="copy-msg">{{ copyMsg }}</span>
              <button type="button" class="btn-icon" :disabled="saveLoading" @click="saveToProject">⬇ Tải về</button>
              <button type="button" class="btn btn-primary btn-sm" :disabled="dbtRunning" @click="runDbt">
                {{ dbtRunning ? '⏳ dbt…' : '🚀 Chạy dbt' }}
              </button>
            </div>
          </div>
          <SqlPreview title="SQL Dimension">
            <pre class="code-block">{{ dim.preview.sql }}</pre>
          </SqlPreview>
          <div v-if="dbtOutput" class="dbt-output" :class="dbtSuccess ? 'dbt-ok' : 'dbt-err'">
            <div class="dbt-output-header">
              <strong>{{ dbtSuccess ? '✅ dbt thành công' : '❌ dbt lỗi' }}</strong>
            </div>
            <pre class="dbt-log">{{ dbtOutput }}</pre>
          </div>
        </template>
      </template>

      <div v-else class="placeholder-hint">
        <span class="ph-icon">📥</span>
        <p>Chọn ít nhất một bảng nguồn để tiếp tục.</p>
      </div>
    </template>

    <!-- ═══ Date ═══ -->
    <template v-else-if="dimType === 'date'">
      <section class="card dim-step mt12">
        <div class="step-header">
          <span class="step-num">2</span>
          <span>Date dimension</span>
        </div>
        <div class="model-grid">
          <div class="form-group span-2">
            <label>Tên model</label>
            <input v-model="dim.config.name" placeholder="dim_date" />
          </div>
          <div class="form-group">
            <label>Năm bắt đầu</label>
            <select v-model.number="dim.config.date_start_year" class="full-width form-select">
              <option v-for="y in yearOptions" :key="'s-' + y" :value="y">{{ y }}</option>
            </select>
          </div>
          <div class="form-group">
            <label>Năm kết thúc</label>
            <select v-model.number="dim.config.date_end_year" class="full-width form-select">
              <option v-for="y in yearOptions" :key="'e-' + y" :value="y">{{ y }}</option>
            </select>
          </div>
          <div class="form-group">
            <label>Ngôn ngữ</label>
            <select v-model="dim.config.date_locale" class="full-width">
              <option value="vi">Tiếng Việt</option>
              <option value="en">English</option>
            </select>
          </div>
          <div class="form-group">
            <label>Materialization</label>
            <select v-model="dim.config.materialization" class="full-width">
              <option v-for="m in allowedMaterializations" :key="m" :value="m">
                {{ m === 'table' ? 'Table' : m === 'view' ? 'View' : 'Incremental' }}
              </option>
            </select>
          </div>
          <label class="checkbox-label span-2 audit-check">
          <input type="checkbox" v-model="dim.config.audit_columns" />
          Thêm cột kiểm toán (created_at, updated_at)
        </label>
      </div>
      </section>

      <div class="actions-row mt12">
        <button
          type="button"
          class="btn btn-primary"
          :disabled="!dim.config.name || !dim.config.date_start_year || !dim.config.date_end_year || dim.loading"
          @click="generate"
        >
          {{ dim.loading ? 'Đang sinh…' : '⚡ Sinh SQL Date' }}
        </button>
        <button type="button" class="btn btn-outline" @click="dim.reset(); dim.config.source_tables.push('')">Làm lại</button>
      </div>
      <p v-if="dim.error" class="error-text">⚠️ {{ dim.error }}</p>
      <template v-if="dim.preview">
        <ValidationResults :items="dim.preview.validation" />
        <div class="result-header mt12">
          <h3 class="result-title">SQL Date</h3>
        <div class="result-actions">
            <button type="button" class="btn-icon" @click="copySql(dim.preview.sql)">📋 Copy</button>
          <span v-if="copyMsg" class="copy-msg">{{ copyMsg }}</span>
            <button type="button" class="btn-icon" :disabled="saveLoading" @click="saveToProject">⬇ Tải về</button>
            <button type="button" class="btn btn-primary btn-sm" :disabled="dbtRunning" @click="runDbt">
              {{ dbtRunning ? '⏳ dbt…' : '🚀 Chạy dbt' }}
          </button>
        </div>
        </div>
        <SqlPreview title="SQL Date Dimension">
          <pre class="code-block">{{ dim.preview.sql }}</pre>
        </SqlPreview>
        <div v-if="dbtOutput" class="dbt-output" :class="dbtSuccess ? 'dbt-ok' : 'dbt-err'">
          <div class="dbt-output-header">
            <strong>{{ dbtSuccess ? '✅ dbt thành công' : '❌ dbt lỗi' }}</strong>
          </div>
          <pre class="dbt-log">{{ dbtOutput }}</pre>
        </div>
      </template>
    </template>
          </div>
</template>

<style scoped>
.dim-view {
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
.card {
  background: var(--c-bg, #fff);
  border: 1px solid var(--c-border);
  border-radius: 10px;
  padding: 16px 18px;
}
.dim-step .step-header {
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
  margin-left: 4px;
  text-transform: uppercase;
  letter-spacing: 0.04em;
}
.mt8 { margin-top: 8px; }
.mt12 { margin-top: 12px; }

/* Loại dimension */
.type-cards {
  display: grid;
  gap: 10px;
}
.type-cards-2 {
  grid-template-columns: repeat(2, 1fr);
}
@media (max-width: 640px) {
  .type-cards-2 {
    grid-template-columns: 1fr;
  }
}
.type-card {
  text-align: left;
  padding: 12px 14px;
  border: 2px solid var(--c-border);
  border-radius: 10px;
  background: var(--c-bg-alt, #f8f9fa);
  cursor: pointer;
  transition: border-color 0.15s, box-shadow 0.15s;
}
.type-card:hover {
  border-color: var(--c-primary);
}
.type-card.active {
  border-color: var(--c-primary);
  box-shadow: 0 0 0 1px var(--c-primary);
  background: var(--c-bg);
}
.type-card-title {
  display: block;
  font-weight: 700;
  font-size: 0.95em;
  color: var(--c-text-bold);
}
.type-card-desc {
  display: block;
  font-size: 0.75em;
  color: var(--c-text-muted);
  margin-top: 4px;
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
.muted {
  color: var(--c-text-muted);
}
.normal-case {
  text-transform: none;
  letter-spacing: 0;
  font-weight: 400;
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
  gap: 4px;
}
.form-group label {
  font-size: 0.72em;
  font-weight: 600;
  color: var(--c-text-bold);
  text-transform: uppercase;
  letter-spacing: 0.05em;
}
.form-group input,
.form-group select,
.tag-add-select {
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
.locked-label {
  font-weight: 700;
  color: var(--c-text-muted);
  text-transform: uppercase;
  font-size: 0.72em;
  letter-spacing: 0.06em;
  min-width: 88px;
}
.locked-value {
  color: var(--c-text-bold);
  flex: 1;
}
.audit-check {
  margin: 0;
  padding-top: 4px;
}
.checkbox-label {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 0.85em;
  cursor: pointer;
}

.subsection {
  margin-top: 4px;
}
.subsection + .subsection {
  margin-top: 20px;
  padding-top: 18px;
  border-top: 1px dashed var(--c-border);
}
.subsection-title {
  font-size: 0.78em;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--c-text-muted);
  margin: 0 0 10px 0;
  display: flex;
  align-items: center;
  gap: 6px;
}
.scd2-block {
  background: rgba(46, 125, 50, 0.04);
  margin: 16px -6px 0;
  padding: 14px 12px 12px;
  border-radius: 8px;
  border: 1px solid rgba(46, 125, 50, 0.15);
}

.field-hint {
  font-size: 0.72em;
  color: var(--c-text-muted);
  margin-top: 4px;
  font-style: italic;
}

.auto-rules-readonly {
  margin: 0;
  font-size: 0.82em;
}
.auto-rule-row {
  display: grid;
  grid-template-columns: 130px 1fr;
  gap: 8px 12px;
  padding: 8px 0;
  border-bottom: 1px solid rgba(0, 0, 0, 0.06);
}
.auto-rule-row:last-child {
  border-bottom: none;
}
.auto-rules-readonly dt {
  font-weight: 600;
  color: var(--c-text-muted);
  margin: 0;
}
.auto-rules-readonly dd {
  margin: 0;
  word-break: break-word;
}
.hash-line {
  font-size: 0.9em;
  background: rgba(0, 0, 0, 0.06);
  padding: 4px 8px;
  border-radius: 6px;
}
.type-hint {
  font-size: 0.88em;
  margin-left: 6px;
}

.scd-validation-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  border-radius: 8px;
  font-size: 0.84em;
  margin-bottom: 12px;
}
.scd-val-error {
  background: #fce4ec;
  border: 1px solid #f48fb1;
  color: #b71c1c;
}
.scd-val-warn {
  background: var(--c-badge-warning-bg);
  border: 1px solid var(--c-warning);
  color: var(--c-badge-warning-text);
}
.scd-val-ok {
  background: var(--c-info-bg);
  border: 1px solid var(--c-info-border);
  color: var(--c-info);
}

.join-required-banner {
  padding: 10px 12px;
  background: rgba(245, 106, 106, 0.08);
  border: 1px solid rgba(245, 106, 106, 0.25);
  border-radius: 8px;
  font-size: 0.85em;
  color: var(--c-danger);
  margin-bottom: 12px;
  font-weight: 500;
}

.actions-row {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.error-text {
  color: var(--c-danger);
  margin-top: 10px;
  font-size: 0.85em;
}
.result-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 8px;
}
.result-title {
  font-size: 0.95em;
  font-weight: 600;
  color: var(--c-success);
  margin: 0;
}
.result-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.btn-icon {
  background: var(--c-bg-alt);
  border: 1px solid var(--c-border);
  border-radius: 8px;
  padding: 6px 12px;
  font-size: 0.8em;
  cursor: pointer;
  color: var(--c-text-bold);
}
.btn-icon:hover {
  border-color: var(--c-primary);
}
.copy-msg {
  font-size: 0.78em;
  color: var(--c-success);
}
.btn-sm {
  padding: 6px 14px;
  font-size: 0.82em;
}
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
.dbt-output {
  margin-top: 12px;
  border-radius: 8px;
  overflow: hidden;
}
.dbt-output-header {
  padding: 8px 12px;
  font-size: 0.8em;
}
.dbt-ok .dbt-output-header {
  background: rgba(73, 191, 157, 0.1);
  color: var(--c-success);
}
.dbt-err .dbt-output-header {
  background: rgba(245, 106, 106, 0.1);
  color: var(--c-danger);
}
.dbt-log {
  background: #1a1d23;
  color: #d4d4d4;
  padding: 12px 14px;
  font-size: 0.78em;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-all;
  max-height: 320px;
  overflow-y: auto;
  margin: 0;
}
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
@media (max-width: 520px) {
  .auto-rule-row {
    grid-template-columns: 1fr;
  }
}
</style>
