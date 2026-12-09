<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { extractApiError, modelsApi, type DimLookup, type ModelSummary } from '@/api/v2'
import HelpTip from '@/components/HelpTip.vue'
import ModelBlueprint from '@/components/ModelBlueprint.vue'
import { useStudioStore } from '@/stores/studio'

const router = useRouter()
const studio = useStudioStore()

const activeTab = ref<'staging' | 'dimension' | 'fact'>('staging')
const previewTab = ref<'visual' | 'sql'>('visual')
const busy = ref(false)
const errorMsg = ref('')
const successMsg = ref('')
const previewSql = ref('')
const previewTitle = ref('Xem trước SQL')

// --- Tab A: Bulk Staging ---
const selectedSourceTables = ref<string[]>([])
const normalizeSnake = ref(true)
const addPkTests = ref(true)
const autoDedup = ref(false)
const detectSoftDelete = ref(true)
const filterDeleted = ref(false)
const stgSourceName = ref('shop')
const stgMaterialized = ref<'view' | 'table'>('view')

// --- Tab B: Dimension ---
const dimStaging = ref('')
const dimName = ref('')
const dimBk = ref('')
const dimExtraBks = ref<string[]>([])
const dimAttrs = ref<string[]>([])
const dimJoinModel = ref('')
const dimJoinLeft = ref('')
const dimJoinRight = ref('')
const dimJoinConstCol = ref('')
const dimJoinConstVal = ref('')
const dimJoinAttrs = ref<string[]>([])
const dimUnknownRow = ref(true)

// --- Tab C: Fact ---
const fctStaging = ref('')
const fctName = ref('')
const fctGrain = ref('')
const fctExtraGrains = ref<string[]>([])
const fctMeasures = ref<string[]>([])
const fctJoinModel = ref('')
const fctJoinLeft = ref('')
const fctJoinRight = ref('')
const fctEventDate = ref('')
const fctEventDateSource = ref<'base' | 'sec'>('base')
const fctLookups = ref<DimLookup[]>([])
const fctCoalesceUnknown = ref(true)
const fctWhere = ref('')

const dimAllBks = computed(() => [dimBk.value, ...dimExtraBks.value].filter(Boolean))
const fctAllGrains = computed(() => [fctGrain.value, ...fctExtraGrains.value].filter(Boolean))

const stagingModels = computed(() => studio.models.filter((m) => m.layer === 'staging'))
const dimModels = computed(() => studio.models.filter((m) => m.kind === 'dimension'))
const factModels = computed(() => studio.models.filter((m) => m.kind === 'fact'))

const dimBaseCols = computed(() => stagingModels.value.find((m) => m.name === dimStaging.value)?.columns || [])
const dimJoinCols = computed(() => stagingModels.value.find((m) => m.name === dimJoinModel.value)?.columns || [])
const fctBaseCols = computed(() => stagingModels.value.find((m) => m.name === fctStaging.value)?.columns || [])
const fctJoinCols = computed(() => stagingModels.value.find((m) => m.name === fctJoinModel.value)?.columns || [])

watch(
  () => studio.tables,
  (list) => {
    selectedSourceTables.value = list.filter((t) => t.kind === 'table').map((t) => t.name)
  },
  { immediate: true },
)

watch(
  () => studio.activeSchema,
  (sch) => {
    if (sch) {
      stgSourceName.value = sch.replace(/^raw_/, '').toLowerCase()
    }
  },
  { immediate: true },
)

watch(dimStaging, (name) => {
  const m = stagingModels.value.find((x) => x.name === name)
  if (!m) return
  const entity = name.includes('__') ? name.split('__').slice(1).join('_') : name.replace(/^stg_/, '')
  dimName.value = `dim_${entity}`
  const pk = m.columns.find((c) => c === 'id' || c.endsWith('_id')) || m.columns[0] || ''
  dimBk.value = pk
  dimExtraBks.value = []
  dimAttrs.value = m.columns.filter((c) => c !== pk)
})

watch(dimJoinModel, (name) => {
  const m = stagingModels.value.find((x) => x.name === name)
  if (!m) {
    dimJoinLeft.value = ''
    dimJoinRight.value = ''
    dimJoinAttrs.value = []
    return
  }
  const common = dimBaseCols.value.find((c) => m.columns.includes(c) && c.endsWith('_id')) || ''
  dimJoinLeft.value = common
  dimJoinRight.value = common
  dimJoinAttrs.value = m.columns.filter((c) => c !== common && !c.endsWith('_at'))
})

watch(fctStaging, async (name) => {
  const m = stagingModels.value.find((x) => x.name === name)
  if (!m) return
  const entity = name.includes('__') ? name.split('__').slice(1).join('_') : name.replace(/^stg_/, '')
  fctName.value = `fct_${entity}`
  const entitySing = entity.replace(/s$/, '')
  const exactPk = m.columns.find((c) => c === 'id' || c === `${entitySing}_id` || c === `${entitySing.split('_').pop()}_id`)
  const c0 = m.columns[0] || ''
  const c1 = m.columns[1] || ''
  const isCombo = !exactPk && /(_code|_id|_no)$/.test(c0) && /(_no|_seq|_line|_item)$/.test(c1)
  fctGrain.value = exactPk || c0
  fctExtraGrains.value = isCombo ? [c1] : []
  const grainSet = new Set([fctGrain.value, ...fctExtraGrains.value])
  fctMeasures.value = m.columns.filter(
    (c) =>
      !grainSet.has(c) &&
      !c.endsWith('_id') &&
      !c.endsWith('_pk') &&
      !c.endsWith('_at') &&
      !c.endsWith('_date') &&
      /(amount|price|qty|quantity|total|cost|fee|discount|revenue|count|duration)/i.test(c),
  )
  const dt = m.columns.find((c) => c.endsWith('_date') || c.endsWith('_at')) || ''
  fctEventDate.value = dt
  fctEventDateSource.value = 'base'
  await refreshSuggestedJoins()
})

watch(fctJoinModel, async (name) => {
  const m = stagingModels.value.find((x) => x.name === name)
  if (!m) {
    fctJoinLeft.value = ''
    fctJoinRight.value = ''
    await refreshSuggestedJoins()
    return
  }
  const common = fctBaseCols.value.find((c) => m.columns.includes(c) && c.endsWith('_id')) || ''
  fctJoinLeft.value = common
  fctJoinRight.value = common
  const secDate = m.columns.find((c) => c.endsWith('_date'))
  if (secDate) {
    fctEventDate.value = secDate
    fctEventDateSource.value = 'sec'
  }
  await refreshSuggestedJoins()
})

function normalizeModelInput(kind: 'dim' | 'fct') {
  if (kind === 'dim' && dimName.value.trim()) {
    const bare = dimName.value.trim().toLowerCase().replace(/^(dim_)+/, '')
    dimName.value = `dim_${bare}`
  }
  if (kind === 'fct' && fctName.value.trim()) {
    const bare = fctName.value.trim().toLowerCase().replace(/^(fct_|fact_)+/, '')
    fctName.value = `fct_${bare}`
  }
}

function toggleAllSourceTables(selectAll: boolean) {
  selectedSourceTables.value = selectAll
    ? studio.tables.filter((t) => t.kind === 'table').map((t) => t.name)
    : []
}

async function handleBulkStaging() {
  errorMsg.value = ''
  successMsg.value = ''
  busy.value = true
  try {
    const { data } = await modelsApi.bulkStaging({
      source_schema: studio.activeSchema,
      source_name: stgSourceName.value || 'raw',
      tables: selectedSourceTables.value,
      materialized: stgMaterialized.value,
      normalize_snake_case: normalizeSnake.value,
      add_pk_tests: addPkTests.value,
      auto_dedup: autoDedup.value,
      detect_soft_delete: detectSoftDelete.value,
      filter_deleted: filterDeleted.value,
    })
    await studio.refreshModels()
    const first = data.created[0]
    if (first) {
      previewTitle.value = first.model_name
      previewSql.value = first.sql
    }
    successMsg.value = `Đã tạo ${data.count} bảng Staging chuẩn dbt (kèm _sources.yml & kiểm tra khóa chính).`
  } catch (err) {
    errorMsg.value = extractApiError(err)
  } finally {
    busy.value = false
  }
}

function dimPayload() {
  normalizeModelInput('dim')
  const joins = dimJoinModel.value
    ? [
        {
          model: dimJoinModel.value,
          left_col: dimJoinLeft.value,
          right_col: dimJoinRight.value,
          attributes: dimJoinAttrs.value,
          constant_col: dimJoinConstCol.value,
          constant_value: dimJoinConstVal.value,
        },
      ]
    : []
  return {
    name: dimName.value,
    staging_model: dimStaging.value,
    business_keys: dimAllBks.value,
    attributes: dimAttrs.value.filter((c) => !dimAllBks.value.includes(c)),
    joins,
    include_unknown_row: dimUnknownRow.value,
  }
}

async function handleDimAction(save: boolean) {
  errorMsg.value = ''
  successMsg.value = ''
  busy.value = true
  try {
    const { data } = save ? await modelsApi.saveDimension(dimPayload()) : await modelsApi.previewDimension(dimPayload())
    previewTitle.value = data.model_name
    previewSql.value = data.sql
    if (!save) previewTab.value = 'sql'
    if (save) {
      await studio.refreshModels()
      successMsg.value = `Đã lưu Dimension '${data.model_name}'.`
    }
  } catch (err) {
    errorMsg.value = extractApiError(err)
  } finally {
    busy.value = false
  }
}

async function handleCreateDimDate() {
  errorMsg.value = ''
  successMsg.value = ''
  busy.value = true
  try {
    const { data } = await modelsApi.createDimDate({ start_date: '2023-01-01', end_date: '2026-12-31' })
    previewTitle.value = data.model_name
    previewSql.value = data.sql
    await studio.refreshModels()
    successMsg.value = 'Đã tạo sẵn bảng chiều thời gian dim_date (2023–2026).'
  } catch (err) {
    errorMsg.value = extractApiError(err)
  } finally {
    busy.value = false
  }
}

async function refreshSuggestedJoins() {
  if (!fctStaging.value) return
  try {
    const { data } = await modelsApi.suggestJoins(fctStaging.value, fctJoinModel.value)
    fctLookups.value = data.suggestions
  } catch {
    // Ignore when no dims exist yet.
  }
}

function removeLookup(idx: number) {
  fctLookups.value.splice(idx, 1)
}

function addManualLookup() {
  const firstDim = dimModels.value.find((d) => d.name !== 'dim_date')
  if (!firstDim) return
  const sk = firstDim.columns.find((c) => c.endsWith('_sk')) || `${firstDim.name.slice(4)}_sk`
  const bk = firstDim.columns.find((c) => c !== sk) || ''
  fctLookups.value.push({
    dim_model: firstDim.name,
    dim_key: bk,
    dim_sk: sk,
    fact_fk: bk,
    fk_source: 'base',
  })
}

function factPayload() {
  normalizeModelInput('fct')
  return {
    name: fctName.value,
    staging_model: fctStaging.value,
    grain_columns: fctAllGrains.value,
    measures: fctMeasures.value,
    join_model: fctJoinModel.value,
    join_left_col: fctJoinLeft.value,
    join_right_col: fctJoinRight.value,
    event_date_column: fctEventDate.value,
    event_date_source: fctEventDateSource.value,
    dim_lookups: fctLookups.value,
    coalesce_unknown_sk: fctCoalesceUnknown.value,
    where_clause: fctWhere.value,
  }
}

async function handleFactAction(save: boolean) {
  errorMsg.value = ''
  successMsg.value = ''
  busy.value = true
  try {
    const { data } = save ? await modelsApi.saveFact(factPayload()) : await modelsApi.previewFact(factPayload())
    previewTitle.value = data.model_name
    previewSql.value = data.sql
    if (!save) previewTab.value = 'sql'
    if (save) {
      await studio.refreshModels()
      successMsg.value = `Đã lưu Fact '${data.model_name}'.`
    }
  } catch (err) {
    errorMsg.value = extractApiError(err)
  } finally {
    busy.value = false
  }
}

async function inspectExistingModel(m: ModelSummary) {
  errorMsg.value = ''
  try {
    const { data } = await modelsApi.get(m.layer, m.name)
    previewTitle.value = `${data.name} (${data.path})`
    previewSql.value = data.sql
    previewTab.value = 'sql'
  } catch (err) {
    errorMsg.value = extractApiError(err)
  }
}

async function deleteExistingModel(m: ModelSummary) {
  errorMsg.value = ''
  try {
    await modelsApi.remove(m.layer, m.name)
    await studio.refreshModels()
    successMsg.value = `Đã xóa mô hình '${m.name}'.`
  } catch (err) {
    errorMsg.value = extractApiError(err)
  }
}

onMounted(async () => {
  await studio.refreshModels().catch(() => {})
})
</script>

<template>
  <section class="models-page">
    <div class="page-head">
      <div>
        <h1>2. Thiết kế Mô hình</h1>
        <p class="muted">
          Tạo lần lượt theo chuẩn ngành: <strong>Staging (Làm sạch)</strong> → <strong>Dimension (Danh mục)</strong> → <strong>Fact (Giao dịch)</strong>.
        </p>
      </div>
      <div class="row-actions">
        <button
          type="button"
          class="btn btn-primary"
          :disabled="studio.models.length === 0"
          @click="router.push('/run')"
        >
          Tiếp tục: Chạy &amp; Kiểm tra →
        </button>
      </div>
    </div>

    <div v-if="!studio.connected" class="alert alert-info">
      Chưa kết nối cơ sở dữ liệu nguồn. Vào <RouterLink to="/sources">Bước 1: Nguồn dữ liệu</RouterLink> để kết nối trước.
    </div>
    <div v-if="errorMsg" class="alert alert-error" role="alert">{{ errorMsg }}</div>
    <div v-if="successMsg" class="alert alert-success">{{ successMsg }}</div>

    <!-- Visual Pipeline Flow Bar: Sources -> Staging -> Dimension -> Fact -->
    <div class="pipeline-flow" role="tablist" aria-label="Dòng chảy tạo mô hình">
      <RouterLink to="/sources" class="flow-card flow-source">
        <span class="flow-step">Nguồn gốc</span>
        <strong>{{ studio.tables.length }} bảng DB</strong>
        <small class="muted">{{ studio.activeSchema || 'Chưa chọn' }}</small>
      </RouterLink>
      <span class="flow-arrow" aria-hidden="true">→</span>

      <button
        type="button"
        role="tab"
        class="flow-card flow-staging"
        :aria-selected="activeTab === 'staging'"
        :class="{ active: activeTab === 'staging', done: stagingModels.length > 0 }"
        @click="activeTab = 'staging'"
      >
        <span class="flow-step">A. Làm sạch (Staging)</span>
        <strong>{{ stagingModels.length }} bảng</strong>
        <small class="muted">Chuẩn hóa 1-1</small>
      </button>
      <span class="flow-arrow" aria-hidden="true">→</span>

      <button
        type="button"
        role="tab"
        class="flow-card flow-dim"
        :aria-selected="activeTab === 'dimension'"
        :class="{ active: activeTab === 'dimension', done: dimModels.length > 0 }"
        @click="activeTab = 'dimension'"
      >
        <span class="flow-step">B. Danh mục (Dimension)</span>
        <strong>{{ dimModels.length }} bảng</strong>
        <small class="muted">Khách hàng, Sản phẩm, Ngày</small>
      </button>
      <span class="flow-arrow" aria-hidden="true">→</span>

      <button
        type="button"
        role="tab"
        class="flow-card flow-fact"
        :aria-selected="activeTab === 'fact'"
        :class="{ active: activeTab === 'fact', done: factModels.length > 0 }"
        @click="activeTab = 'fact'"
      >
        <span class="flow-step">C. Giao dịch (Fact)</span>
        <strong>{{ factModels.length }} bảng</strong>
        <small class="muted">Nối Dim + Số liệu</small>
      </button>
    </div>

    <div class="workspace-grid">
      <!-- LEFT: Minimalist Form -->
      <div class="card">
        <!-- TAB A: STAGING BULK -->
        <template v-if="activeTab === 'staging'">
          <h2 class="card-title">
            Sinh hàng loạt Staging
            <HelpTip
              text="Staging là lớp làm sạch 1-1 từ bảng gốc: chuẩn hóa tên cột đồng nhất và kiểm tra khóa chính, chưa gộp nhiều bảng."
              example="VD: raw_shop.customers → stg_shop__customers"
            />
          </h2>

          <div class="row-actions" style="margin-bottom: 10px">
            <button type="button" class="btn btn-sm" @click="toggleAllSourceTables(true)">Chọn tất cả</button>
            <button type="button" class="btn btn-sm" @click="toggleAllSourceTables(false)">Bỏ chọn</button>
            <span class="muted">Đã chọn {{ selectedSourceTables.length }}/{{ studio.tables.length }} bảng</span>
          </div>

          <div class="check-list">
            <label v-for="t in studio.tables" :key="t.name" :for="`stg-tbl-${t.name}`" class="check-row">
              <input :id="`stg-tbl-${t.name}`" v-model="selectedSourceTables" :name="`stg_tbl_${t.name}`" type="checkbox" :value="t.name" />
              <span>{{ t.name }}</span>
              <span class="badge">{{ t.row_count ?? 'view' }}</span>
            </label>
            <p v-if="studio.tables.length === 0" class="muted">Chưa có bảng nguồn. Hãy kết nối DB ở Bước 1.</p>
          </div>

          <div class="toggle-stack">
            <label for="stg-opt-snake" class="toggle-line">
              <input id="stg-opt-snake" v-model="normalizeSnake" name="normalize_snake" type="checkbox" />
              <span>Tự động chuẩn hóa tên cột sang <code>snake_case</code> (VD: <code>FullName</code> → <code>full_name</code>)</span>
            </label>
            <label for="stg-opt-pk" class="toggle-line">
              <input id="stg-opt-pk" v-model="addPkTests" name="add_pk_tests" type="checkbox" />
              <span>Tự động thêm kiểm tra <code>unique</code> + <code>not_null</code> cho khóa chính</span>
            </label>
          </div>

          <details class="advanced-box">
            <summary>Nâng cao: Xử lý DB thực tế (Loại trùng, Xóa mềm, Tên nguồn)</summary>
            <div class="toggle-stack">
              <label for="stg-opt-dedup" class="toggle-line">
                <input id="stg-opt-dedup" v-model="autoDedup" name="auto_dedup" type="checkbox" />
                <span>Tự động loại dòng trùng khóa chính (giữ dòng mới nhất theo cột ngày)</span>
              </label>
              <label for="stg-opt-sd" class="toggle-line">
                <input id="stg-opt-sd" v-model="detectSoftDelete" name="detect_soft_delete" type="checkbox" />
                <span>Chuẩn hóa cột xóa mềm (<code>deleted_at</code> → <code>is_deleted</code>)</span>
              </label>
              <label v-if="detectSoftDelete" for="stg-opt-fdel" class="toggle-line">
                <input id="stg-opt-fdel" v-model="filterDeleted" name="filter_deleted" type="checkbox" />
                <span>Lọc bỏ các dòng đã bị xóa mềm khỏi Staging</span>
              </label>
            </div>
            <div class="grid-2">
              <div class="field">
                <label for="stg-source-name">Tên nhóm nguồn (source_name)</label>
                <input id="stg-source-name" v-model="stgSourceName" name="source_name" type="text" />
              </div>
              <div class="field">
                <label for="stg-mat">Kiểu lưu trữ</label>
                <select id="stg-mat" v-model="stgMaterialized" name="materialized">
                  <option value="view">View (Khuyên dùng - nhẹ)</option>
                  <option value="table">Table</option>
                </select>
              </div>
            </div>
          </details>

          <button
            type="button"
            class="btn btn-primary"
            :disabled="!studio.connected || selectedSourceTables.length === 0 || busy"
            @click="handleBulkStaging"
          >
            {{ busy ? 'Đang sinh mã...' : `Sinh hàng loạt ${selectedSourceTables.length} bảng Staging` }}
          </button>
        </template>

        <!-- TAB B: DIMENSION -->
        <template v-else-if="activeTab === 'dimension'">
          <div class="dim-head">
            <h2 class="card-title" style="margin-bottom: 0">
              Tạo bảng Danh mục (Dimension)
              <HelpTip
                text="Dimension lưu thông tin mô tả đối tượng để lọc và nhóm báo cáo (Khách hàng, Sản phẩm, Thời gian). Tự tạo khóa kỹ thuật (Surrogate Key)."
                example="VD: dim_customers, dim_products, dim_date"
              />
            </h2>
            <button type="button" class="btn btn-sm" :disabled="busy" @click="handleCreateDimDate">
              + Tạo nhanh dim_date
            </button>
          </div>

          <p v-if="stagingModels.length === 0" class="alert alert-info" style="margin-top: 12px">
            Hãy tạo bảng Staging ở Tab A trước để làm đầu vào cho Dimension.
          </p>

          <div v-else style="margin-top: 12px">
            <div class="field">
              <label for="dim-stg">1. Bảng Staging nguồn</label>
              <select id="dim-stg" v-model="dimStaging" name="dim_staging">
                <option value="">-- Chọn bảng Staging --</option>
                <option v-for="m in stagingModels" :key="m.name" :value="m.name">{{ m.name }}</option>
              </select>
            </div>

            <div class="grid-2">
              <div class="field">
                <label for="dim-name">2. Tên bảng Dimension</label>
                <input
                  id="dim-name"
                  v-model="dimName"
                  name="dim_name"
                  type="text"
                  placeholder="dim_customers"
                  @blur="normalizeModelInput('dim')"
                />
              </div>
              <div class="field">
                <label for="dim-bk">
                  3. Khóa nghiệp vụ (Business Key)
                  <HelpTip text="Cột định danh duy nhất của đối tượng trong hệ thống gốc." example="VD: customer_id, product_id" />
                </label>
                <select id="dim-bk" v-model="dimBk" name="dim_bk">
                  <option value="">-- Chọn cột khóa --</option>
                  <option v-for="c in dimBaseCols" :key="c" :value="c">{{ c }}</option>
                </select>
              </div>
            </div>

            <div class="field">
              <span class="field-heading">4. Cột thuộc tính giữ lại ({{ dimAttrs.length }})</span>
              <div v-if="dimBaseCols.length > 0" class="chip-grid">
                <label v-for="c in dimBaseCols.filter((x) => x !== dimBk)" :key="c" :for="`dim-attr-${c}`" class="chip-check">
                  <input :id="`dim-attr-${c}`" v-model="dimAttrs" :name="`dim_attr_${c}`" type="checkbox" :value="c" />
                  <span>{{ c }}</span>
                </label>
              </div>
              <p v-else class="muted">Chọn bảng Staging ở bước 1 để hiện danh sách cột thuộc tính.</p>
            </div>

            <details class="advanced-box">
              <summary>Nâng cao: Khóa ghép (Composite Key), nối bảng phụ / Polymorphic &amp; Unknown (-1)</summary>
              <div v-if="dimBaseCols.length > 1" class="field">
                <span class="field-heading">Thêm cột khóa ghép (nếu bảng không có 1 ID duy nhất)</span>
                <div class="chip-grid">
                  <label v-for="c in dimBaseCols.filter((x) => x !== dimBk)" :key="`ebk-${c}`" :for="`dim-ebk-${c}`" class="chip-check">
                    <input :id="`dim-ebk-${c}`" v-model="dimExtraBks" :name="`dim_ebk_${c}`" type="checkbox" :value="c" />
                    <span>{{ c }}</span>
                  </label>
                </div>
              </div>
              <div class="field">
                <label for="dim-join-tbl">Nối thêm bảng Staging phụ</label>
                <select id="dim-join-tbl" v-model="dimJoinModel" name="dim_join_model">
                  <option value="">Không nối bảng phụ</option>
                  <option v-for="m in stagingModels.filter((x) => x.name !== dimStaging)" :key="m.name" :value="m.name">
                    {{ m.name }}
                  </option>
                </select>
              </div>
              <div v-if="dimJoinModel" class="grid-2">
                <div class="field">
                  <label for="dim-join-l">Cột nối bảng chính</label>
                  <select id="dim-join-l" v-model="dimJoinLeft" name="dim_join_left">
                    <option v-for="c in dimBaseCols" :key="c" :value="c">{{ c }}</option>
                  </select>
                </div>
                <div class="field">
                  <label for="dim-join-r">Cột nối bảng phụ</label>
                  <select id="dim-join-r" v-model="dimJoinRight" name="dim_join_right">
                    <option v-for="c in dimJoinCols" :key="c" :value="c">{{ c }}</option>
                  </select>
                </div>
              </div>
              <div v-if="dimJoinModel" class="grid-2">
                <div class="field">
                  <label for="dim-jcc">Điều kiện hằng số / Polymorphic (cột)</label>
                  <select id="dim-jcc" v-model="dimJoinConstCol" name="dim_join_const_col">
                    <option value="">Không lọc hằng số</option>
                    <option v-for="c in dimBaseCols" :key="c" :value="c">{{ c }}</option>
                  </select>
                </div>
                <div v-if="dimJoinConstCol" class="field">
                  <label for="dim-jcv">Giá trị hằng số</label>
                  <input id="dim-jcv" v-model="dimJoinConstVal" name="dim_join_const_val" type="text" placeholder="VD: User" />
                </div>
              </div>
              <div v-if="dimJoinModel && dimJoinCols.length > 0" class="field">
                <span class="field-heading">Cột lấy thêm từ bảng phụ</span>
                <div class="chip-grid">
                  <label v-for="c in dimJoinCols" :key="c" :for="`dim-jattr-${c}`" class="chip-check">
                    <input :id="`dim-jattr-${c}`" v-model="dimJoinAttrs" :name="`dim_jattr_${c}`" type="checkbox" :value="c" />
                    <span>{{ c }}</span>
                  </label>
                </div>
              </div>
              <label for="dim-opt-unk" class="toggle-line">
                <input id="dim-opt-unk" v-model="dimUnknownRow" name="dim_unknown_row" type="checkbox" />
                <span>Thêm dòng mặc định <code>Unknown (-1)</code> để khớp các dòng Fact mồ côi</span>
              </label>
            </details>

            <div class="row-actions">
              <button type="button" class="btn" :disabled="!dimStaging || !dimBk || busy" @click="handleDimAction(false)">
                Xem trước SQL
              </button>
              <button type="button" class="btn btn-primary" :disabled="!dimStaging || !dimBk || busy" @click="handleDimAction(true)">
                Lưu Dimension
              </button>
            </div>
          </div>
        </template>

        <!-- TAB C: FACT -->
        <template v-else>
          <h2 class="card-title">
            Tạo bảng Giao dịch / Chỉ số (Fact)
            <HelpTip
              text="Fact lưu các sự kiện và con số đo lường (doanh thu, số lượng), nối sang các bảng Dimension qua khóa kỹ thuật."
              example="VD: fct_order_items nối sang dim_products và dim_customers"
            />
          </h2>

          <p v-if="stagingModels.length === 0" class="alert alert-info">
            Hãy tạo bảng Staging ở Tab A trước để làm đầu vào cho Fact.
          </p>

          <div v-else>
            <div class="field">
              <label for="fct-stg">1. Bảng Staging giao dịch chính</label>
              <select id="fct-stg" v-model="fctStaging" name="fct_staging">
                <option value="">-- Chọn bảng Staging --</option>
                <option v-for="m in stagingModels" :key="m.name" :value="m.name">{{ m.name }}</option>
              </select>
            </div>

            <div class="grid-2">
              <div class="field">
                <label for="fct-name">2. Tên bảng Fact</label>
                <input
                  id="fct-name"
                  v-model="fctName"
                  name="fct_name"
                  type="text"
                  placeholder="fct_order_items"
                  @blur="normalizeModelInput('fct')"
                />
              </div>
              <div class="field">
                <label for="fct-grain">
                  3. Khóa định danh dòng (Grain)
                  <HelpTip
                    text="Mỗi dòng trong bảng Fact đại diện cho 1 đơn vị sự kiện nào? Cột này phải duy nhất cho từng dòng."
                    example="VD: order_item_id cho bảng chi tiết đơn hàng"
                  />
                </label>
                <select id="fct-grain" v-model="fctGrain" name="fct_grain">
                  <option value="">-- Chọn cột Grain --</option>
                  <option v-for="c in fctBaseCols" :key="c" :value="c">{{ c }}</option>
                </select>
              </div>
            </div>

            <div class="field">
              <span class="field-heading">4. Cột số liệu đo lường (Measures: {{ fctMeasures.length }})</span>
              <div v-if="fctBaseCols.length > 0" class="chip-grid">
                <label v-for="c in fctBaseCols.filter((x) => x !== fctGrain)" :key="c" :for="`fct-m-${c}`" class="chip-check">
                  <input :id="`fct-m-${c}`" v-model="fctMeasures" :name="`fct_m_${c}`" type="checkbox" :value="c" />
                  <span>{{ c }}</span>
                </label>
              </div>
              <p v-else class="muted">Chọn bảng Staging ở bước 1 để hiện danh sách cột số liệu.</p>
            </div>

            <!-- Dimension lookups -->
            <div class="field">
              <div class="dim-head">
                <span class="field-heading">5. Nối sang bảng Dimension ({{ fctLookups.length }})</span>
                <div class="row-actions">
                  <button type="button" class="btn btn-sm" :disabled="!fctStaging" @click="refreshSuggestedJoins">
                    ✨ Tự gợi ý nối Dim
                  </button>
                  <button type="button" class="btn btn-sm" :disabled="dimModels.length === 0" @click="addManualLookup">
                    + Thêm nối
                  </button>
                </div>
              </div>
              <div v-if="fctLookups.length > 0" class="lookup-list">
                <div v-for="(lk, idx) in fctLookups" :key="idx" class="lookup-row">
                  <div class="row-actions">
                    <span class="badge badge-success">{{ lk.dim_model }}</span>
                    <span class="muted">
                      {{ lk.fk_source === 'sec' ? 'bảng phụ' : 'bảng chính' }}.<code>{{ lk.fact_fk }}</code> = <code>{{ lk.dim_key }}</code>
                    </span>
                    <span v-if="lk.constant_col && lk.constant_value" class="badge badge-accent">
                      Polymorphic: {{ lk.constant_col }} = '{{ lk.constant_value }}'
                    </span>
                  </div>
                  <button type="button" class="btn btn-sm btn-danger" @click="removeLookup(idx)">Bỏ</button>
                </div>
              </div>
              <p v-else class="muted">Chưa có liên kết Dimension (bấm "Tự gợi ý nối Dim" — hỗ trợ cả bảng Polymorphic).</p>
            </div>

            <details class="advanced-box">
              <summary>Nâng cao: Grain ghép nhiều cột, nối Staging phụ, bảo toàn Orphan (-1) &amp; WHERE</summary>
              <div v-if="fctBaseCols.length > 1" class="field">
                <span class="field-heading">Thêm cột Grain ghép (Composite Grain, VD: invoice_code + line_no)</span>
                <div class="chip-grid">
                  <label v-for="c in fctBaseCols.filter((x) => x !== fctGrain)" :key="`egr-${c}`" :for="`fct-egr-${c}`" class="chip-check">
                    <input :id="`fct-egr-${c}`" v-model="fctExtraGrains" :name="`fct_egr_${c}`" type="checkbox" :value="c" />
                    <span>{{ c }}</span>
                  </label>
                </div>
              </div>
              <label for="fct-opt-orphan" class="toggle-line" style="margin-bottom: 10px">
                <input id="fct-opt-orphan" v-model="fctCoalesceUnknown" name="fct_coalesce_unknown" type="checkbox" />
                <span>Bảo toàn dòng thiếu khóa Dimension (<code>COALESCE(sk, '-1')</code>, không làm rơi giao dịch)</span>
              </label>
              <div class="field">
                <label for="fct-join-tbl">Bảng Staging phụ (cung cấp thêm khóa nối / ngày đơn)</label>
                <select id="fct-join-tbl" v-model="fctJoinModel" name="fct_join_model">
                  <option value="">Không nối bảng phụ</option>
                  <option v-for="m in stagingModels.filter((x) => x.name !== fctStaging)" :key="m.name" :value="m.name">
                    {{ m.name }}
                  </option>
                </select>
              </div>
              <div v-if="fctJoinModel" class="grid-2">
                <div class="field">
                  <label for="fct-jl">Cột nối bảng chính</label>
                  <select id="fct-jl" v-model="fctJoinLeft" name="fct_join_left">
                    <option v-for="c in fctBaseCols" :key="c" :value="c">{{ c }}</option>
                  </select>
                </div>
                <div class="field">
                  <label for="fct-jr">Cột nối bảng phụ</label>
                  <select id="fct-jr" v-model="fctJoinRight" name="fct_join_right">
                    <option v-for="c in fctJoinCols" :key="c" :value="c">{{ c }}</option>
                  </select>
                </div>
              </div>
              <div class="grid-2">
                <div class="field">
                  <label for="fct-ed">Cột ngày sự kiện</label>
                  <select id="fct-ed" v-model="fctEventDate" name="fct_event_date">
                    <option value="">Không chọn</option>
                    <option v-for="c in (fctEventDateSource === 'sec' ? fctJoinCols : fctBaseCols)" :key="c" :value="c">
                      {{ c }}
                    </option>
                  </select>
                </div>
                <div v-if="fctJoinModel" class="field">
                  <label for="fct-ed-src">Nguồn cột ngày</label>
                  <select id="fct-ed-src" v-model="fctEventDateSource" name="fct_event_date_src">
                    <option value="base">Từ bảng chính</option>
                    <option value="sec">Từ bảng phụ</option>
                  </select>
                </div>
              </div>
              <div class="field">
                <label for="fct-where">Điều kiện lọc WHERE (tùy chọn)</label>
                <input id="fct-where" v-model="fctWhere" name="fct_where" type="text" placeholder="VD: base.quantity > 0" />
              </div>
            </details>

            <div class="row-actions">
              <button
                type="button"
                class="btn"
                :disabled="!fctStaging || !fctGrain || fctMeasures.length === 0 || busy"
                @click="handleFactAction(false)"
              >
                Xem trước SQL
              </button>
              <button
                type="button"
                class="btn btn-primary"
                :disabled="!fctStaging || !fctGrain || fctMeasures.length === 0 || busy"
                @click="handleFactAction(true)"
              >
                Lưu Fact
              </button>
            </div>
          </div>
        </template>
      </div>

      <!-- RIGHT: Visual Blueprint + SQL Preview + Layer-Grouped Models -->
      <div class="right-col">
        <div class="card">
          <div class="preview-head">
            <div class="preview-tabs" role="tablist" aria-label="Chế độ xem trước">
              <button
                type="button"
                role="tab"
                class="ptab"
                :aria-selected="previewTab === 'visual'"
                :class="{ active: previewTab === 'visual' }"
                @click="previewTab = 'visual'"
              >
                Sơ đồ trực quan
              </button>
              <button
                type="button"
                role="tab"
                class="ptab"
                :aria-selected="previewTab === 'sql'"
                :class="{ active: previewTab === 'sql' }"
                @click="previewTab = 'sql'"
              >
                Mã SQL dbt
              </button>
            </div>
            <span v-if="previewTab === 'sql' && previewSql" class="muted">{{ previewTitle }}</span>
          </div>

          <ModelBlueprint
            v-if="previewTab === 'visual'"
            :mode="activeTab"
            :source-schema="studio.activeSchema"
            :source-name="stgSourceName"
            :selected-tables="selectedSourceTables"
            :normalize-snake="normalizeSnake"
            :add-pk-tests="addPkTests"
            :auto-dedup="autoDedup"
            :detect-soft-delete="detectSoftDelete"
            :dim-name="dimName"
            :dim-staging="dimStaging"
            :dim-bks="dimAllBks"
            :dim-attrs="dimAttrs"
            :dim-join-model="dimJoinModel"
            :dim-join-left="dimJoinLeft"
            :dim-join-right="dimJoinRight"
            :dim-join-attrs="dimJoinAttrs"
            :dim-unknown-row="dimUnknownRow"
            :fct-name="fctName"
            :fct-staging="fctStaging"
            :fct-grains="fctAllGrains"
            :fct-measures="fctMeasures"
            :fct-join-model="fctJoinModel"
            :fct-join-left="fctJoinLeft"
            :fct-join-right="fctJoinRight"
            :fct-event-date="fctEventDate"
            :fct-lookups="fctLookups"
            :fct-coalesce-unknown="fctCoalesceUnknown"
          />

          <template v-else>
            <pre v-if="previewSql" class="sql-box">{{ previewSql }}</pre>
            <p v-else class="muted">Bấm "Xem trước SQL", "Lưu" hoặc chọn 1 mô hình bên dưới để xem mã SQL chuẩn dbt.</p>
          </template>
        </div>

        <div class="card">
          <h2 class="card-title">Mô hình đã tạo theo từng tầng ({{ studio.models.length }})</h2>
          <div v-if="studio.models.length === 0" class="muted">Chưa có tệp mô hình nào trong dự án.</div>
          <div v-else class="grouped-models">
            <div
              v-for="grp in [
                { key: 'staging', title: 'A. Staging (Làm sạch)', cls: 'badge-accent', items: stagingModels },
                { key: 'dimension', title: 'B. Dimension (Danh mục)', cls: 'badge-success', items: dimModels },
                { key: 'fact', title: 'C. Fact (Giao dịch)', cls: 'badge-warning', items: factModels },
              ]"
              :key="grp.key"
              class="model-group"
            >
              <div class="group-label">
                <span>{{ grp.title }}</span>
                <span class="badge" :class="grp.cls">{{ grp.items.length }}</span>
              </div>
              <ul v-if="grp.items.length > 0" class="model-list">
                <li v-for="m in grp.items" :key="m.path" class="model-row">
                  <button type="button" class="model-link" @click="inspectExistingModel(m)">
                    <strong>{{ m.name }}</strong>
                    <span class="muted">{{ m.lines }} dòng</span>
                  </button>
                  <button type="button" class="btn btn-sm btn-danger" @click="deleteExistingModel(m)">Xóa</button>
                </li>
              </ul>
              <p v-else class="muted" style="font-size: 12px">Chưa có bảng</p>
            </div>
          </div>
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
.pipeline-flow {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr) auto minmax(0, 1fr) auto minmax(0, 1fr);
  gap: 8px;
  align-items: center;
  margin-bottom: 16px;
}
.flow-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  padding: 10px 13px;
  border-radius: var(--radius);
  border: 1px solid var(--border);
  border-left: 4px solid var(--border);
  background: var(--surface);
  color: var(--text);
  cursor: pointer;
  text-align: left;
  transition: border-color 0.15s ease, background 0.15s ease, transform 0.12s ease;
}
.flow-card:hover {
  background: var(--surface-2);
}
.flow-card.flow-source {
  border-left-color: #64748b;
}
.flow-card.flow-staging {
  border-left-color: #2563eb;
}
.flow-card.flow-dim {
  border-left-color: #16a34a;
}
.flow-card.flow-fact {
  border-left-color: #d97706;
}
.flow-card.active {
  background: var(--accent-soft);
  border-color: var(--accent);
  transform: translateY(-1px);
}
.flow-step {
  font-size: 12px;
  font-weight: 700;
  color: var(--text-muted);
}
.flow-card.active .flow-step {
  color: var(--accent);
}
.flow-card strong {
  font-size: 15px;
}
.flow-arrow {
  font-size: 16px;
  font-weight: 700;
  color: var(--text-muted);
}
.preview-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.preview-tabs {
  display: inline-flex;
  padding: 3px;
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  border: 1px solid var(--border);
  gap: 4px;
}
.ptab {
  padding: 5px 11px;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: var(--text-muted);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}
.ptab.active {
  background: var(--surface);
  color: var(--accent);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.08);
}
.grouped-models {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.group-label {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12.5px;
  font-weight: 700;
  color: var(--text-muted);
  margin-bottom: 5px;
}
@media (max-width: 960px) {
  .pipeline-flow {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .flow-arrow {
    display: none;
  }
}
.workspace-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 0.85fr);
  gap: 16px;
  align-items: start;
}
.right-col {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.check-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 240px;
  overflow-y: auto;
  padding: 8px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  margin-bottom: 12px;
}
.check-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 5px 6px;
  border-radius: 5px;
  font-size: 13.5px;
  cursor: pointer;
}
.check-row:hover {
  background: var(--surface-2);
}
.check-row .badge {
  margin-left: auto;
}
.toggle-stack {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 12px;
}
.toggle-line {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13.5px;
  cursor: pointer;
}
.dim-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.chip-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}
.chip-check {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 9px;
  border-radius: 6px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  font-size: 13px;
  cursor: pointer;
}
.lookup-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 6px;
}
.lookup-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 10px;
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  border: 1px solid var(--border);
  font-size: 13px;
}
.model-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 300px;
  overflow-y: auto;
}
.model-row {
  display: flex;
  align-items: center;
  gap: 8px;
}
.model-link {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text);
  cursor: pointer;
  text-align: left;
  font-size: 13px;
}
.model-link:hover {
  border-color: var(--accent);
}
.model-link strong {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.model-link .badge {
  flex-shrink: 0;
}
.model-link .muted {
  margin-left: auto;
  white-space: nowrap;
  flex-shrink: 0;
}
.field-heading {
  font-size: 13px;
  font-weight: 600;
  color: var(--text);
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
@media (max-width: 960px) {
  .workspace-grid {
    grid-template-columns: 1fr;
  }
}
</style>
