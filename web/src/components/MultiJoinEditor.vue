<script setup lang="ts">
import type { JoinSpec, ModelSummary } from '@/api/v2'

const props = defineProps<{
  joins: JoinSpec[]
  baseModel: string
  baseCols: string[]
  stagingModels: ModelSummary[]
  showAttributes?: boolean
  idPrefix: string
}>()

const emit = defineEmits<{
  'update:joins': [value: JoinSpec[]]
}>()

function colsOf(modelName: string): string[] {
  if (!modelName || modelName === 'base' || modelName === props.baseModel) return props.baseCols
  return props.stagingModels.find((m) => m.name === modelName)?.columns || props.baseCols
}

function leftSourcesFor(idx: number): Array<{ value: string; label: string }> {
  const opts = [{ value: 'base', label: `Bảng chính (${props.baseModel})` }]
  for (let i = 0; i < idx; i++) {
    const prev = props.joins[i]
    if (prev?.model) {
      opts.push({ value: prev.model, label: `Bảng phụ #${i + 1} (${prev.model})` })
    }
  }
  return opts
}

function addJoin() {
  const candidates = props.stagingModels
  const first = candidates.find((m) => m.name !== props.baseModel) || candidates[0]
  if (!first) return
  const common = props.baseCols.find((c) => first.columns.includes(c) && c.endsWith('_id')) || ''
  emit('update:joins', [
    ...props.joins,
    {
      left_source: 'base',
      model: first.name,
      left_col: common || props.baseCols[0] || '',
      right_col: common || first.columns[0] || '',
      extra_on: [],
      attributes: props.showAttributes ? first.columns.filter((c) => c !== common && !c.endsWith('_at')) : [],
      constant_col: '',
      constant_value: '',
    },
  ])
}

function updateJoin(idx: number, patch: Partial<JoinSpec>) {
  emit(
    'update:joins',
    props.joins.map((j, i) => (i === idx ? { ...j, ...patch } : j)),
  )
}

function onModelChange(idx: number, modelName: string) {
  const curLeftSrc = props.joins[idx]?.left_source || 'base'
  const leftCols = colsOf(curLeftSrc)
  const rightCols = colsOf(modelName)
  const common = leftCols.find((c) => rightCols.includes(c) && c.endsWith('_id')) || ''
  updateJoin(idx, {
    model: modelName,
    left_col: common || leftCols[0] || '',
    right_col: common || rightCols[0] || '',
    attributes: props.showAttributes ? rightCols.filter((c) => c !== common && !c.endsWith('_at')) : [],
  })
}

function addExtraOn(idx: number) {
  const j = props.joins[idx]
  if (!j) return
  const lcols = colsOf(j.left_source || 'base')
  const rcols = colsOf(j.model)
  const next = [...(j.extra_on || []), { left_col: lcols[0] || '', right_col: rcols[0] || '' }]
  updateJoin(idx, { extra_on: next })
}

function updateExtraOn(idx: number, eidx: number, key: 'left_col' | 'right_col', val: string) {
  const j = props.joins[idx]
  if (!j) return
  const next = (j.extra_on || []).map((p, i) => (i === eidx ? { ...p, [key]: val } : p))
  updateJoin(idx, { extra_on: next })
}

function removeExtraOn(idx: number, eidx: number) {
  const j = props.joins[idx]
  if (!j) return
  updateJoin(idx, { extra_on: (j.extra_on || []).filter((_, i) => i !== eidx) })
}

function toggleAttr(idx: number, col: string) {
  const cur = props.joins[idx]?.attributes || []
  const next = cur.includes(col) ? cur.filter((x) => x !== col) : [...cur, col]
  updateJoin(idx, { attributes: next })
}

function removeJoin(idx: number) {
  emit(
    'update:joins',
    props.joins.filter((_, i) => i !== idx),
  )
}
</script>

<template>
  <div class="mj-wrap">
    <div class="mj-head">
      <span class="field-heading">Nối bảng Staging phụ ({{ joins.length }})</span>
      <button type="button" class="btn btn-sm" :disabled="stagingModels.length === 0" @click="addJoin">
        + Thêm bảng phụ
      </button>
    </div>

    <div v-for="(j, idx) in joins" :key="idx" class="mj-card">
      <div class="mj-top">
        <span class="badge badge-accent">JOIN #{{ idx + 1 }}</span>
        <div class="row-actions">
          <button type="button" class="btn btn-sm" @click="addExtraOn(idx)">+ Thêm cặp cột nối</button>
          <button type="button" class="btn btn-sm btn-danger" @click="removeJoin(idx)">Bỏ</button>
        </div>
      </div>

      <div class="mj-grid">
        <div class="mj-field">
          <label :for="`${idPrefix}-ls-${idx}`">Nối từ (bên trái)</label>
          <select
            :id="`${idPrefix}-ls-${idx}`"
            :value="j.left_source || 'base'"
            :name="`${idPrefix}_ls_${idx}`"
            @change="updateJoin(idx, { left_source: ($event.target as HTMLSelectElement).value })"
          >
            <option v-for="opt in leftSourcesFor(idx)" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
          </select>
        </div>
        <div class="mj-field">
          <label :for="`${idPrefix}-jm-${idx}`">Bảng Staging phụ (bên phải)</label>
          <select
            :id="`${idPrefix}-jm-${idx}`"
            :value="j.model"
            :name="`${idPrefix}_jm_${idx}`"
            @change="onModelChange(idx, ($event.target as HTMLSelectElement).value)"
          >
            <option v-for="m in stagingModels" :key="m.name" :value="m.name">
              {{ m.name }}{{ m.name === baseModel ? ' (Tự nối)' : '' }}
            </option>
          </select>
        </div>
      </div>

      <div class="mj-grid">
        <div class="mj-field">
          <label :for="`${idPrefix}-jl-${idx}`">Cột bên trái</label>
          <select
            :id="`${idPrefix}-jl-${idx}`"
            :value="j.left_col"
            :name="`${idPrefix}_jl_${idx}`"
            @change="updateJoin(idx, { left_col: ($event.target as HTMLSelectElement).value })"
          >
            <option v-for="c in colsOf(j.left_source || 'base')" :key="c" :value="c">{{ c }}</option>
          </select>
        </div>
        <div class="mj-field">
          <label :for="`${idPrefix}-jr-${idx}`">Cột bên phải</label>
          <select
            :id="`${idPrefix}-jr-${idx}`"
            :value="j.right_col"
            :name="`${idPrefix}_jr_${idx}`"
            @change="updateJoin(idx, { right_col: ($event.target as HTMLSelectElement).value })"
          >
            <option v-for="c in colsOf(j.model)" :key="c" :value="c">{{ c }}</option>
          </select>
        </div>
      </div>

      <!-- Optional extra composite join key pairs (e.g. FX rate currency_code + date) -->
      <div v-for="(ep, eidx) in (j.extra_on || [])" :key="eidx" class="mj-extra-row">
        <select
          :id="`${idPrefix}-el-${idx}-${eidx}`"
          :value="ep.left_col"
          :aria-label="`Cột nối bổ sung bên trái ${eidx + 1}`"
          @change="updateExtraOn(idx, eidx, 'left_col', ($event.target as HTMLSelectElement).value)"
        >
          <option v-for="c in colsOf(j.left_source || 'base')" :key="c" :value="c">{{ c }}</option>
        </select>
        <span class="muted">=</span>
        <select
          :id="`${idPrefix}-er-${idx}-${eidx}`"
          :value="ep.right_col"
          :aria-label="`Cột nối bổ sung bên phải ${eidx + 1}`"
          @change="updateExtraOn(idx, eidx, 'right_col', ($event.target as HTMLSelectElement).value)"
        >
          <option v-for="c in colsOf(j.model)" :key="c" :value="c">{{ c }}</option>
        </select>
        <button type="button" class="btn btn-sm btn-danger" @click="removeExtraOn(idx, eidx)">×</button>
      </div>

      <div class="mj-grid">
        <div class="mj-field">
          <label :for="`${idPrefix}-jc-${idx}`">Điều kiện hằng / Polymorphic (cột)</label>
          <select
            :id="`${idPrefix}-jc-${idx}`"
            :value="j.constant_col || ''"
            :name="`${idPrefix}_jc_${idx}`"
            @change="updateJoin(idx, { constant_col: ($event.target as HTMLSelectElement).value })"
          >
            <option value="">Không lọc hằng số</option>
            <option v-for="c in colsOf(j.left_source || 'base')" :key="c" :value="c">{{ c }}</option>
          </select>
        </div>
        <div v-if="j.constant_col" class="mj-field">
          <label :for="`${idPrefix}-jv-${idx}`">Giá trị hằng số</label>
          <input
            :id="`${idPrefix}-jv-${idx}`"
            :value="j.constant_value || ''"
            :name="`${idPrefix}_jv_${idx}`"
            type="text"
            placeholder="VD: User"
            @input="updateJoin(idx, { constant_value: ($event.target as HTMLInputElement).value })"
          />
        </div>
      </div>

      <div v-if="showAttributes && colsOf(j.model).length > 0" class="mj-field">
        <span class="mj-sub">Cột lấy thêm từ {{ j.model }}</span>
        <div class="chip-grid">
          <label v-for="c in colsOf(j.model)" :key="c" :for="`${idPrefix}-ja-${idx}-${c}`" class="chip-check">
            <input
              :id="`${idPrefix}-ja-${idx}-${c}`"
              type="checkbox"
              :checked="(j.attributes || []).includes(c)"
              @change="toggleAttr(idx, c)"
            />
            <span>{{ c }}</span>
          </label>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.mj-wrap {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 10px;
}
.mj-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.mj-card {
  padding: 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--surface);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.mj-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}
.mj-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}
.mj-extra-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr) auto;
  align-items: center;
  gap: 6px;
}
.mj-extra-row select {
  padding: 5px 8px;
  font-size: 12.5px;
}
.mj-field {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.mj-field label,
.mj-sub {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--text-muted);
}
.mj-field select,
.mj-field input {
  padding: 5px 8px;
  font-size: 12.5px;
}
.chip-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.chip-check {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 8px;
  border-radius: 5px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  font-size: 12px;
  cursor: pointer;
}
</style>
