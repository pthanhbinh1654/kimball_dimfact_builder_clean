<script setup lang="ts">
import type { DimLookup, JoinSpec, ModelSummary } from '@/api/v2'

const props = defineProps<{
  lookups: DimLookup[]
  dimModels: ModelSummary[]
  baseCols: string[]
  stagingModels: ModelSummary[]
  secJoins: JoinSpec[]
}>()

const emit = defineEmits<{
  'update:lookups': [value: DimLookup[]]
}>()

function colsForSource(fkSource: string): string[] {
  if (!fkSource || fkSource === 'base') return props.baseCols
  if (fkSource === 'sec' && props.secJoins[0]?.model) {
    return props.stagingModels.find((m) => m.name === props.secJoins[0]?.model)?.columns || []
  }
  const aliasMatch = /^(?:j|sec)(\d+)$/.exec(fkSource)
  if (aliasMatch) {
    const target = props.secJoins[Number(aliasMatch[1]) - 1]?.model
    if (target) return props.stagingModels.find((m) => m.name === target)?.columns || []
  }
  return props.stagingModels.find((m) => m.name === fkSource)?.columns || props.baseCols
}

function colsForDim(dimName: string): string[] {
  return props.dimModels.find((d) => d.name === dimName)?.columns || []
}

function updateRow(idx: number, patch: Partial<DimLookup>) {
  const next = props.lookups.map((row, i) => (i === idx ? { ...row, ...patch } : row))
  emit('update:lookups', next)
}

function onSourceChange(idx: number, newSource: string) {
  const cur = props.lookups[idx]
  if (!cur) return
  const cols = colsForSource(newSource)
  const nextFk = cols.includes(cur.fact_fk)
    ? cur.fact_fk
    : (cols.includes(cur.dim_key) ? cur.dim_key : (cols[0] || ''))
  const nextConst = cur.constant_col && cols.includes(cur.constant_col) ? cur.constant_col : ''
  updateRow(idx, {
    fk_source: newSource,
    fact_fk: nextFk,
    constant_col: nextConst,
    constant_value: nextConst ? cur.constant_value : '',
  })
}

function onDimChange(idx: number, dimName: string) {
  const cur = props.lookups[idx]
  const cols = colsForDim(dimName)
  const sk = cols.find((c) => c.endsWith('_sk')) || `${dimName.replace(/^dim_/, '')}_sk`
  const bk = cols.find((c) => c !== sk) || ''
  const srcCols = colsForSource(cur?.fk_source || 'base')
  const matchedFk = srcCols.includes(bk) ? bk : (cur?.fact_fk || srcCols[0] || '')
  updateRow(idx, { dim_model: dimName, dim_sk: sk, dim_key: bk, fact_fk: matchedFk })
}

function removeRow(idx: number) {
  emit(
    'update:lookups',
    props.lookups.filter((_, i) => i !== idx),
  )
}
</script>

<template>
  <div v-if="lookups.length > 0" class="lk-list">
    <div v-for="(lk, idx) in lookups" :key="idx" class="lk-card">
      <div class="lk-top">
        <span class="badge badge-success">#{{ idx + 1 }} {{ lk.dim_model }}</span>
        <span v-if="lk.constant_col && lk.constant_value" class="badge badge-accent">
          Polymorphic: {{ lk.constant_col }} = '{{ lk.constant_value }}'
        </span>
        <button type="button" class="btn btn-sm btn-danger" style="margin-left: auto" @click="removeRow(idx)">
          Bỏ
        </button>
      </div>

      <div class="lk-grid">
        <div class="lk-field">
          <label :for="`lk-dim-${idx}`">Bảng Dimension</label>
          <select
            :id="`lk-dim-${idx}`"
            :value="lk.dim_model"
            :name="`lk_dim_${idx}`"
            @change="onDimChange(idx, ($event.target as HTMLSelectElement).value)"
          >
            <option v-for="d in dimModels.filter((x) => x.name !== 'dim_date')" :key="d.name" :value="d.name">
              {{ d.name }}
            </option>
          </select>
        </div>

        <div class="lk-field">
          <label :for="`lk-src-${idx}`">Lấy FK từ</label>
          <select
            :id="`lk-src-${idx}`"
            :value="lk.fk_source || 'base'"
            :name="`lk_src_${idx}`"
            @change="onSourceChange(idx, ($event.target as HTMLSelectElement).value)"
          >
            <option value="base">Bảng chính</option>
            <option v-for="(sj, si) in secJoins.filter((x) => x.model)" :key="`${sj.model}-${si}`" :value="si === 0 ? 'sec' : `sec${si + 1}`">
              Bảng phụ #{{ si + 1 }}: {{ sj.model }}
            </option>
          </select>
        </div>

        <div class="lk-field">
          <label :for="`lk-fk-${idx}`">Cột FK ở Fact</label>
          <select
            :id="`lk-fk-${idx}`"
            :value="lk.fact_fk"
            :name="`lk_fk_${idx}`"
            @change="updateRow(idx, { fact_fk: ($event.target as HTMLSelectElement).value })"
          >
            <option value="">-- Chọn cột --</option>
            <option v-for="c in colsForSource(lk.fk_source || 'base')" :key="c" :value="c">{{ c }}</option>
          </select>
        </div>

        <div class="lk-field">
          <label :for="`lk-dk-${idx}`">Khớp cột ở Dim</label>
          <select
            :id="`lk-dk-${idx}`"
            :value="lk.dim_key"
            :name="`lk_dk_${idx}`"
            @change="updateRow(idx, { dim_key: ($event.target as HTMLSelectElement).value })"
          >
            <option value="">-- Chọn cột --</option>
            <option v-for="c in colsForDim(lk.dim_model)" :key="c" :value="c">{{ c }}</option>
          </select>
        </div>
      </div>

      <div class="lk-poly">
        <div class="lk-field">
          <label :for="`lk-out-${idx}`">Tên cột SK đầu ra (Role-Playing alias)</label>
          <input
            :id="`lk-out-${idx}`"
            :value="lk.output_alias || ''"
            :name="`lk_out_${idx}`"
            type="text"
            :placeholder="lk.dim_sk || 'vd: sender_branch_sk'"
            @input="updateRow(idx, { output_alias: ($event.target as HTMLInputElement).value })"
          />
        </div>
        <div class="lk-field">
          <label :for="`lk-pc-${idx}`">Điều kiện hằng / Polymorphic (cột, tùy chọn)</label>
          <select
            :id="`lk-pc-${idx}`"
            :value="lk.constant_col || ''"
            :name="`lk_pc_${idx}`"
            @change="updateRow(idx, { constant_col: ($event.target as HTMLSelectElement).value })"
          >
            <option value="">Không lọc hằng số</option>
            <option v-for="c in colsForSource(lk.fk_source || 'base')" :key="c" :value="c">{{ c }}</option>
          </select>
        </div>
        <div v-if="lk.constant_col" class="lk-field">
          <label :for="`lk-pv-${idx}`">Giá trị hằng số</label>
          <input
            :id="`lk-pv-${idx}`"
            :value="lk.constant_value || ''"
            :name="`lk_pv_${idx}`"
            type="text"
            placeholder="VD: User"
            @input="updateRow(idx, { constant_value: ($event.target as HTMLInputElement).value })"
          />
        </div>
      </div>
    </div>
  </div>
  <p v-else class="muted">
    Chưa có liên kết Dimension — bấm "✨ Tự gợi ý nối Dim" hoặc "+ Thêm nối" để chỉnh tay.
  </p>
</template>

<style scoped>
.lk-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 6px;
}
.lk-card {
  padding: 10px;
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  border: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.lk-top {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.lk-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}
.lk-poly {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  padding-top: 6px;
  border-top: 1px dashed var(--border);
}
.lk-field {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.lk-field label {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--text-muted);
}
.lk-field select,
.lk-field input {
  padding: 5px 8px;
  font-size: 12.5px;
}
@media (max-width: 640px) {
  .lk-grid,
  .lk-poly {
    grid-template-columns: 1fr;
  }
}
</style>
