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

function colsOfModel(modelName: string): string[] {
  if (!modelName) return []
  if (modelName === props.baseModel) return props.baseCols
  return props.stagingModels.find((m) => m.name === modelName)?.columns || []
}

function colsOf(sourceKey: string, joinsSnapshot: JoinSpec[] = props.joins): string[] {
  if (!sourceKey || sourceKey === 'base' || sourceKey === props.baseModel) return props.baseCols
  const m = /^j(\d+)$/.exec(sourceKey)
  if (m) {
    const prev = joinsSnapshot[Number(m[1]) - 1]
    return prev?.model ? colsOfModel(prev.model) : props.baseCols
  }
  return colsOfModel(sourceKey).length > 0 ? colsOfModel(sourceKey) : props.baseCols
}

function normalizeLeftSource(j: JoinSpec, idx: number): string {
  const raw = (j.left_source || 'base').trim()
  if (raw === 'base') return 'base'
  const m = /^j(\d+)$/.exec(raw)
  if (m && Number(m[1]) >= 1 && Number(m[1]) <= idx) return raw
  for (let i = 0; i < idx; i++) {
    if (props.joins[i]?.model === raw) return `j${i + 1}`
  }
  return 'base'
}

function findBestKeyPair(leftCols: string[], rightCols: string[]): { leftCol: string; rightCol: string; matched: boolean } {
  const firstRight = rightCols[0]
  if (firstRight && leftCols.includes(firstRight)) {
    return { leftCol: firstRight, rightCol: firstRight, matched: true }
  }
  const sharedFk = leftCols.find(
    (c, i) => i > 0 && rightCols.includes(c) && /(_id|_code|_pk)$/.test(c),
  )
  if (sharedFk) return { leftCol: sharedFk, rightCol: sharedFk, matched: true }
  const sharedAny = leftCols.find((c) => rightCols.includes(c) && /(_id|_code|_pk)$/.test(c))
  if (sharedAny) return { leftCol: sharedAny, rightCol: sharedAny, matched: true }
  return { leftCol: leftCols[0] || '', rightCol: rightCols[0] || '', matched: false }
}

function leftSourcesFor(idx: number): Array<{ value: string; label: string }> {
  const opts = [{ value: 'base', label: `Bảng chính (${props.baseModel})` }]
  for (let i = 0; i < idx; i++) {
    const prev = props.joins[i]
    if (prev?.model) {
      opts.push({ value: `j${i + 1}`, label: `Bảng phụ #${i + 1} (${prev.model})` })
    }
  }
  return opts
}

function defaultAttrs(rightCols: string[], joinKey: string): string[] {
  return props.showAttributes ? rightCols.filter((c) => c !== joinKey && !c.endsWith('_at')) : []
}

function addJoin() {
  const candidates = props.stagingModels
  if (candidates.length === 0) return
  const used = new Set([props.baseModel, ...props.joins.map((j) => j.model)])
  const unused = candidates.filter((m) => !used.has(m.name))

  let chosenLeftSrc = 'base'
  let chosenModel: ModelSummary | undefined
  let chosenPair = { leftCol: '', rightCol: '', matched: false }

  // 1. Prefer chaining off the previous join (Snowflake 3+ levels, e.g. org_branches -> org_regions)
  if (props.joins.length > 0) {
    const prevIdx = props.joins.length - 1
    const prevJoin = props.joins[prevIdx]
    const prevCols = prevJoin ? colsOfModel(prevJoin.model).filter((c) => c !== prevJoin.right_col) : []
    for (const m of unused) {
      const pair = findBestKeyPair(prevCols, m.columns)
      if (pair.matched) {
        chosenLeftSrc = `j${prevIdx + 1}`
        chosenModel = m
        chosenPair = pair
        break
      }
    }
  }

  // 2. Otherwise match a shared *_id / *_code with base
  if (!chosenModel) {
    for (const m of unused) {
      const pair = findBestKeyPair(props.baseCols, m.columns)
      if (pair.matched) {
        chosenLeftSrc = 'base'
        chosenModel = m
        chosenPair = pair
        break
      }
    }
  }

  // 3. Fallback to first unused or first available staging model
  if (!chosenModel) {
    chosenModel = unused[0] || candidates.find((m) => m.name !== props.baseModel) || candidates[0]
    if (!chosenModel) return
    chosenPair = findBestKeyPair(props.baseCols, chosenModel.columns)
  }

  const finalModel = chosenModel
  emit('update:joins', [
    ...props.joins,
    {
      left_source: chosenLeftSrc,
      model: finalModel.name,
      left_col: chosenPair.leftCol,
      right_col: chosenPair.rightCol,
      extra_on: [],
      attributes: defaultAttrs(finalModel.columns, chosenPair.rightCol),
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

function onLeftSourceChange(idx: number, newLeftSrc: string) {
  const cur = props.joins[idx]
  if (!cur) return
  const leftCols = colsOf(newLeftSrc)
  const rightCols = colsOfModel(cur.model)
  const pair = findBestKeyPair(leftCols, rightCols)
  const nextLeftCol = pair.matched
    ? pair.leftCol
    : (leftCols.includes(cur.left_col) ? cur.left_col : (leftCols[0] || ''))
  const nextRightCol = pair.matched
    ? pair.rightCol
    : (rightCols.includes(cur.right_col) ? cur.right_col : (rightCols[0] || ''))
  const nextExtra = (cur.extra_on || []).map((ep) => ({
    left_col: leftCols.includes(ep.left_col) ? ep.left_col : (leftCols[0] || ''),
    right_col: ep.right_col,
  }))
  const nextConstCol = cur.constant_col && leftCols.includes(cur.constant_col) ? cur.constant_col : ''
  updateJoin(idx, {
    left_source: newLeftSrc,
    left_col: nextLeftCol,
    right_col: nextRightCol,
    extra_on: nextExtra,
    constant_col: nextConstCol,
    constant_value: nextConstCol ? cur.constant_value : '',
    attributes: pair.matched ? defaultAttrs(rightCols, nextRightCol) : cur.attributes,
  })
}

function onModelChange(idx: number, modelName: string) {
  const cur = props.joins[idx]
  const curLeftSrc = cur ? normalizeLeftSource(cur, idx) : 'base'
  const leftCols = colsOf(curLeftSrc)
  const rightCols = colsOfModel(modelName)
  const pair = findBestKeyPair(leftCols, rightCols)

  const updated = props.joins.map((j, i) => {
    if (i === idx) {
      return {
        ...j,
        left_source: curLeftSrc,
        model: modelName,
        left_col: pair.leftCol,
        right_col: pair.rightCol,
        extra_on: [],
        attributes: defaultAttrs(rightCols, pair.rightCol),
      }
    }
    // Cascade-revalidate downstream joins that attach to this join (#idx + 1)
    if (i > idx && normalizeLeftSource(j, i) === `j${idx + 1}`) {
      const dsRightCols = colsOfModel(j.model)
      const dsPair = findBestKeyPair(rightCols, dsRightCols)
      const dsLeftCol = dsPair.matched
        ? dsPair.leftCol
        : (rightCols.includes(j.left_col) ? j.left_col : (rightCols[0] || ''))
      const dsRightCol = dsPair.matched
        ? dsPair.rightCol
        : (dsRightCols.includes(j.right_col) ? j.right_col : (dsRightCols[0] || ''))
      return {
        ...j,
        left_source: `j${idx + 1}`,
        left_col: dsLeftCol,
        right_col: dsRightCol,
      }
    }
    return j
  })
  emit('update:joins', updated)
}

function addExtraOn(idx: number) {
  const j = props.joins[idx]
  if (!j) return
  const lcols = colsOf(normalizeLeftSource(j, idx))
  const rcols = colsOfModel(j.model)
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
  const removedAlias = `j${idx + 1}`
  const kept = props.joins.filter((_, i) => i !== idx)
  const remapped = kept.map((j, newIdx) => {
    const oldIdx = newIdx >= idx ? newIdx + 1 : newIdx
    const norm = normalizeLeftSource(j, oldIdx)
    if (norm === removedAlias) {
      const rightCols = colsOfModel(j.model)
      const pair = findBestKeyPair(props.baseCols, rightCols)
      return { ...j, left_source: 'base', left_col: pair.leftCol, right_col: pair.rightCol }
    }
    const m = /^j(\d+)$/.exec(norm)
    if (m && Number(m[1]) > idx + 1) {
      return { ...j, left_source: `j${Number(m[1]) - 1}` }
    }
    return { ...j, left_source: norm }
  })
  emit('update:joins', remapped)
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
            :value="normalizeLeftSource(j, idx)"
            :name="`${idPrefix}_ls_${idx}`"
            @change="onLeftSourceChange(idx, ($event.target as HTMLSelectElement).value)"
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
            <option v-for="c in colsOf(normalizeLeftSource(j, idx))" :key="c" :value="c">{{ c }}</option>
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
            <option v-for="c in colsOfModel(j.model)" :key="c" :value="c">{{ c }}</option>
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
          <option v-for="c in colsOf(normalizeLeftSource(j, idx))" :key="c" :value="c">{{ c }}</option>
        </select>
        <span class="muted">=</span>
        <select
          :id="`${idPrefix}-er-${idx}-${eidx}`"
          :value="ep.right_col"
          :aria-label="`Cột nối bổ sung bên phải ${eidx + 1}`"
          @change="updateExtraOn(idx, eidx, 'right_col', ($event.target as HTMLSelectElement).value)"
        >
          <option v-for="c in colsOfModel(j.model)" :key="c" :value="c">{{ c }}</option>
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
            <option v-for="c in colsOf(normalizeLeftSource(j, idx))" :key="c" :value="c">{{ c }}</option>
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

      <div v-if="showAttributes && colsOfModel(j.model).length > 0" class="mj-field">
        <span class="mj-sub">Cột lấy thêm từ {{ j.model }}</span>
        <div class="chip-grid">
          <label v-for="c in colsOfModel(j.model)" :key="c" :for="`${idPrefix}-ja-${idx}-${c}`" class="chip-check">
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
