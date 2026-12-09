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
  return props.stagingModels.find((m) => m.name === modelName)?.columns || []
}

function addJoin() {
  const candidates = props.stagingModels.filter((m) => m.name !== props.baseModel)
  const first = candidates[0]
  if (!first) return
  const common = props.baseCols.find((c) => first.columns.includes(c) && c.endsWith('_id')) || ''
  emit('update:joins', [
    ...props.joins,
    {
      model: first.name,
      left_col: common || props.baseCols[0] || '',
      right_col: common || first.columns[0] || '',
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
  const rightCols = colsOf(modelName)
  const common = props.baseCols.find((c) => rightCols.includes(c) && c.endsWith('_id')) || ''
  updateJoin(idx, {
    model: modelName,
    left_col: common || props.baseCols[0] || '',
    right_col: common || rightCols[0] || '',
    attributes: props.showAttributes ? rightCols.filter((c) => c !== common && !c.endsWith('_at')) : [],
  })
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
      <button
        type="button"
        class="btn btn-sm"
        :disabled="stagingModels.filter((m) => m.name !== baseModel).length === 0"
        @click="addJoin"
      >
        + Thêm bảng phụ
      </button>
    </div>

    <div v-for="(j, idx) in joins" :key="idx" class="mj-card">
      <div class="mj-top">
        <span class="badge badge-accent">JOIN #{{ idx + 1 }}</span>
        <button type="button" class="btn btn-sm btn-danger" @click="removeJoin(idx)">Bỏ</button>
      </div>

      <div class="mj-field">
        <label :for="`${idPrefix}-jm-${idx}`">Bảng Staging phụ</label>
        <select
          :id="`${idPrefix}-jm-${idx}`"
          :value="j.model"
          :name="`${idPrefix}_jm_${idx}`"
          @change="onModelChange(idx, ($event.target as HTMLSelectElement).value)"
        >
          <option v-for="m in stagingModels.filter((x) => x.name !== baseModel)" :key="m.name" :value="m.name">
            {{ m.name }}
          </option>
        </select>
      </div>

      <div class="mj-grid">
        <div class="mj-field">
          <label :for="`${idPrefix}-jl-${idx}`">Cột bảng chính</label>
          <select
            :id="`${idPrefix}-jl-${idx}`"
            :value="j.left_col"
            :name="`${idPrefix}_jl_${idx}`"
            @change="updateJoin(idx, { left_col: ($event.target as HTMLSelectElement).value })"
          >
            <option v-for="c in baseCols" :key="c" :value="c">{{ c }}</option>
          </select>
        </div>
        <div class="mj-field">
          <label :for="`${idPrefix}-jr-${idx}`">Cột bảng phụ</label>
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
            <option v-for="c in baseCols" :key="c" :value="c">{{ c }}</option>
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
}
.mj-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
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
