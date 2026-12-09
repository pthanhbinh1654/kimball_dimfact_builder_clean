<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { DimLookup, ModelSummary } from '@/api/v2'
import FactLookupEditor from '@/components/FactLookupEditor.vue'

interface UnionSourceBranch {
  staging_model: string
  tag_value: string
  column_map: Record<string, string>
}

const props = defineProps<{
  stagingModels: ModelSummary[]
  dimModels: ModelSummary[]
  busy: boolean
}>()

const emit = defineEmits<{
  preview: [payload: Record<string, unknown>]
  save: [payload: Record<string, unknown>]
}>()

const fctName = ref('fct_payments')
const tagColumn = ref('channel')
const coalesceUnknown = ref(true)
const grainCol = ref('')
const targetCols = ref<string[]>([])
const branches = ref<UnionSourceBranch[]>([])
const lookups = ref<DimLookup[]>([])

function colsOf(modelName: string): string[] {
  return props.stagingModels.find((m) => m.name === modelName)?.columns || []
}

function defaultTag(modelName: string): string {
  const bare = modelName.includes('__') ? modelName.split('__').slice(1).join('_') : modelName.replace(/^stg_/, '')
  const parts = bare.split('_')
  return parts[parts.length - 1] || bare
}

function semanticBucket(col: string): string {
  const c = col.toLowerCase()
  if (/(txn_id|payment_id|trans_id|event_id|log_id)/.test(c)) return 'txn_id'
  if (/(contract|order|invoice|ref)/.test(c)) return 'contract_code'
  if (/(amount|total|paid|price|value)/.test(c)) return 'paid_amount'
  if (/(paid_at|txn_time|event_ts|created_at|time|date)/.test(c)) return 'paid_at'
  return c
}

function autoAlignColumns() {
  if (branches.value.length === 0) return
  const firstCols = colsOf(branches.value[0]?.staging_model || '')
  if (firstCols.length === 0) return

  const targets: string[] = []
  const bucketByTarget: Record<string, string> = {}
  for (const col of firstCols) {
    const b = semanticBucket(col)
    const tgt = b === 'txn_id' || b === 'contract_code' || b === 'paid_amount' || b === 'paid_at' ? b : col
    if (!targets.includes(tgt)) {
      targets.push(tgt)
      bucketByTarget[tgt] = b
    }
  }
  targetCols.value = targets
  grainCol.value = targets[0] || ''

  branches.value = branches.value.map((br) => {
    const srcCols = colsOf(br.staging_model)
    const cmap: Record<string, string> = {}
    for (const tgt of targets) {
      const exact = srcCols.find((c) => c === tgt)
      const byBucket = srcCols.find((c) => semanticBucket(c) === bucketByTarget[tgt])
      cmap[tgt] = exact || byBucket || ''
    }
    return { ...br, column_map: cmap }
  })

  // Auto-suggest Dim lookups matching target columns
  const nextLookups: DimLookup[] = []
  for (const d of props.dimModels) {
    if (d.name === 'dim_date') continue
    const sk = d.columns.find((c) => c.endsWith('_sk')) || `${d.name.slice(4)}_sk`
    const bk = d.columns.find((c) => c !== sk) || ''
    if (bk && targets.includes(bk)) {
      nextLookups.push({
        dim_model: d.name,
        dim_key: bk,
        dim_sk: sk,
        fact_fk: bk,
        fk_source: 'base',
      })
    }
  }
  lookups.value = nextLookups
}

function initDefaults() {
  if (branches.value.length >= 2 || props.stagingModels.length < 2) return
  const payModels = props.stagingModels.filter((m) => /payment/i.test(m.name))
  const pick = payModels.length >= 2 ? payModels.slice(0, 2) : props.stagingModels.slice(0, 2)
  branches.value = pick.map((m) => ({
    staging_model: m.name,
    tag_value: defaultTag(m.name),
    column_map: {},
  }))
  if (payModels.length >= 2) fctName.value = 'fct_payments'
  autoAlignColumns()
}

watch(() => props.stagingModels, initDefaults, { immediate: true })

function addBranch() {
  const used = new Set(branches.value.map((b) => b.staging_model))
  const cand = props.stagingModels.find((m) => !used.has(m.name)) || props.stagingModels[0]
  if (!cand) return
  const cmap: Record<string, string> = {}
  for (const tgt of targetCols.value) {
    cmap[tgt] = cand.columns.find((c) => c === tgt || semanticBucket(c) === semanticBucket(tgt)) || ''
  }
  branches.value = [...branches.value, { staging_model: cand.name, tag_value: defaultTag(cand.name), column_map: cmap }]
}

function removeBranch(idx: number) {
  if (branches.value.length <= 2) return
  branches.value = branches.value.filter((_, i) => i !== idx)
}

function onBranchModelChange(idx: number, modelName: string) {
  const cols = colsOf(modelName)
  branches.value = branches.value.map((b, i) => {
    if (i !== idx) return b
    const cmap: Record<string, string> = {}
    for (const tgt of targetCols.value) {
      cmap[tgt] = cols.find((c) => c === tgt || semanticBucket(c) === semanticBucket(tgt)) || ''
    }
    return { staging_model: modelName, tag_value: defaultTag(modelName), column_map: cmap }
  })
}

function addTargetCol() {
  const name = `col_${targetCols.value.length + 1}`
  targetCols.value = [...targetCols.value, name]
}

function renameTargetCol(idx: number, nextName: string) {
  const old = targetCols.value[idx]
  const clean = nextName.trim().toLowerCase().replace(/[^a-z0-9_]/g, '_')
  if (!old || !clean || old === clean) return
  targetCols.value = targetCols.value.map((c, i) => (i === idx ? clean : c))
  branches.value = branches.value.map((b) => {
    const nextMap = { ...b.column_map }
    nextMap[clean] = nextMap[old] || ''
    delete nextMap[old]
    return { ...b, column_map: nextMap }
  })
  if (grainCol.value === old) grainCol.value = clean
}

function removeTargetCol(idx: number) {
  const removed = targetCols.value[idx]
  targetCols.value = targetCols.value.filter((_, i) => i !== idx)
  if (grainCol.value === removed) grainCol.value = targetCols.value[0] || ''
}

function setCell(branchIdx: number, tgt: string, srcCol: string) {
  branches.value = branches.value.map((b, i) =>
    i === branchIdx ? { ...b, column_map: { ...b.column_map, [tgt]: srcCol } } : b,
  )
}

function addManualLookup() {
  const firstDim = props.dimModels.find((d) => d.name !== 'dim_date')
  if (!firstDim) return
  const sk = firstDim.columns.find((c) => c.endsWith('_sk')) || `${firstDim.name.slice(4)}_sk`
  const bk = firstDim.columns.find((c) => c !== sk) || ''
  lookups.value = [
    ...lookups.value,
    {
      dim_model: firstDim.name,
      dim_key: bk,
      dim_sk: sk,
      fact_fk: targetCols.value.includes(bk) ? bk : targetCols.value[0] || '',
      fk_source: 'base',
    },
  ]
}

const canSubmit = computed(() => !props.busy && branches.value.length >= 2 && targetCols.value.length > 0 && Boolean(fctName.value.trim()))

function buildPayload(): Record<string, unknown> {
  return {
    name: fctName.value.trim(),
    tag_column: tagColumn.value.trim(),
    target_columns: targetCols.value,
    grain_columns: grainCol.value ? [grainCol.value] : [targetCols.value[0] || ''],
    sources: branches.value,
    dim_lookups: lookups.value,
    coalesce_unknown_sk: coalesceUnknown.value,
  }
}
</script>

<template>
  <div class="uf-wrap">
    <div class="grid-2">
      <div class="field">
        <label for="uf-name">1. Tên bảng Fact hợp nhất</label>
        <input id="uf-name" v-model="fctName" type="text" placeholder="fct_payments" />
      </div>
      <div class="field">
        <label for="uf-tag-col">2. Cột đánh dấu nguồn (tùy chọn)</label>
        <input id="uf-tag-col" v-model="tagColumn" type="text" placeholder="channel" />
      </div>
    </div>

    <!-- Sources list -->
    <div class="field">
      <div class="uf-head">
        <span class="field-heading">3. Các bảng Staging đầu vào ({{ branches.length }} nguồn)</span>
        <div class="row-actions">
          <button type="button" class="btn btn-sm" @click="autoAlignColumns">✨ Tự ghép cột</button>
          <button type="button" class="btn btn-sm" @click="addBranch">+ Thêm nguồn</button>
        </div>
      </div>

      <div v-for="(br, bi) in branches" :key="bi" class="uf-branch">
        <span class="badge badge-accent">#{{ bi + 1 }}</span>
        <select
          :id="`uf-src-${bi}`"
          :value="br.staging_model"
          aria-label="Bảng Staging nguồn"
          @change="onBranchModelChange(bi, ($event.target as HTMLSelectElement).value)"
        >
          <option v-for="m in stagingModels" :key="m.name" :value="m.name">{{ m.name }}</option>
        </select>
        <input
          v-if="tagColumn"
          :id="`uf-tag-${bi}`"
          v-model="br.tag_value"
          type="text"
          aria-label="Nhãn nguồn"
          placeholder="vd: bank"
          class="tag-inp"
        />
        <button v-if="branches.length > 2" type="button" class="btn btn-sm btn-danger" @click="removeBranch(bi)">×</button>
      </div>
    </div>

    <!-- Column alignment grid -->
    <div class="field">
      <div class="uf-head">
        <span class="field-heading">4. Ánh xạ cột đích ({{ targetCols.length }} cột)</span>
        <button type="button" class="btn btn-sm" @click="addTargetCol">+ Thêm cột đích</button>
      </div>

      <div class="map-scroll">
        <table class="map-table">
          <thead>
            <tr>
              <th>Cột đích</th>
              <th v-for="(br, bi) in branches" :key="`th-${bi}`">Nguồn #{{ bi + 1 }} ({{ br.tag_value || bi + 1 }})</th>
              <th />
            </tr>
          </thead>
          <tbody>
            <tr v-for="(tgt, ti) in targetCols" :key="`${tgt}-${ti}`">
              <td>
                <input
                  :value="tgt"
                  type="text"
                  class="col-inp"
                  aria-label="Tên cột đích"
                  @change="renameTargetCol(ti, ($event.target as HTMLInputElement).value)"
                />
              </td>
              <td v-for="(br, bi) in branches" :key="`td-${ti}-${bi}`">
                <select
                  :value="br.column_map[tgt] || ''"
                  class="col-sel"
                  @change="setCell(bi, tgt, ($event.target as HTMLSelectElement).value)"
                >
                  <option value="">NULL (không có)</option>
                  <option v-for="c in colsOf(br.staging_model)" :key="c" :value="c">{{ c }}</option>
                </select>
              </td>
              <td>
                <button type="button" class="btn btn-sm btn-danger" @click="removeTargetCol(ti)">×</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="grid-2">
      <div class="field">
        <label for="uf-grain">5. Khóa định danh dòng (Grain)</label>
        <select id="uf-grain" v-model="grainCol">
          <option v-for="c in targetCols" :key="c" :value="c">{{ c }}</option>
        </select>
      </div>
      <div class="field" style="justify-content: flex-end">
        <label for="uf-orphan" class="toggle-line">
          <input id="uf-orphan" v-model="coalesceUnknown" type="checkbox" />
          <span>Bảo toàn khóa Dimension mồ côi (<code>'-1'</code>)</span>
        </label>
      </div>
    </div>

    <div class="field">
      <div class="uf-head">
        <span class="field-heading">Nối sang bảng Dimension ({{ lookups.length }})</span>
        <button type="button" class="btn btn-sm" :disabled="dimModels.length === 0" @click="addManualLookup">+ Thêm nối</button>
      </div>
      <FactLookupEditor
        v-model:lookups="lookups"
        :dim-models="dimModels"
        :base-cols="targetCols"
        :staging-models="stagingModels"
        :sec-joins="[]"
      />
    </div>

    <div class="row-actions">
      <button type="button" class="btn" :disabled="!canSubmit" @click="emit('preview', buildPayload())">
        Xem trước SQL
      </button>
      <button type="button" class="btn btn-primary" :disabled="!canSubmit" @click="emit('save', buildPayload())">
        Lưu Fact (UNION ALL)
      </button>
    </div>
  </div>
</template>

<style scoped>
.uf-wrap {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.uf-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 6px;
}
.uf-branch {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}
.uf-branch select {
  flex: 1;
  min-width: 0;
}
.tag-inp {
  width: 110px;
}
.map-scroll {
  overflow-x: auto;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
}
.map-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12.5px;
}
.map-table th,
.map-table td {
  padding: 6px;
  border-bottom: 1px solid var(--border);
  text-align: left;
}
.map-table thead th {
  background: var(--surface-2);
  font-size: 12px;
}
.col-inp,
.col-sel {
  width: 100%;
  padding: 4px 7px;
  font-size: 12.5px;
}
.field-heading {
  font-size: 13px;
  font-weight: 600;
}
.toggle-line {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 13px;
  cursor: pointer;
}
</style>
