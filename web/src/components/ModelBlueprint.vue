<script setup lang="ts">
import type { DimLookup, JoinSpec } from '@/api/v2'

defineProps<{
  mode: 'staging' | 'dimension' | 'fact'
  // Staging visual props
  sourceSchema?: string
  sourceName?: string
  selectedTables?: string[]
  normalizeSnake?: boolean
  addPkTests?: boolean
  autoDedup?: boolean
  detectSoftDelete?: boolean
  // Dimension visual props
  dimName?: string
  dimStaging?: string
  dimBks?: string[]
  dimAttrs?: string[]
  dimJoins?: JoinSpec[]
  dimUnknownRow?: boolean
  dimScd2?: boolean
  // Fact visual props
  fctName?: string
  fctStaging?: string
  fctGrains?: string[]
  fctMeasures?: string[]
  fctJoins?: JoinSpec[]
  fctEventDate?: string
  fctLookups?: DimLookup[]
  fctCoalesceUnknown?: boolean
  fctIsFactless?: boolean
  fctIncremental?: boolean
  fctIncrCol?: string
}>()

function leftTag(j: JoinSpec, joins: JoinSpec[] | undefined): string {
  const src = (j.left_source || 'base').trim()
  if (!src || src === 'base') return 'Chính'
  const m = /^j(\d+)$/.exec(src)
  if (m) return `#${m[1]}`
  const idx = (joins || []).findIndex((x) => x.model === src)
  return idx >= 0 ? `#${idx + 1}` : 'Chính'
}
</script>

<template>
  <div class="bp-root">
    <!-- STAGING BLUEPRINT -->
    <template v-if="mode === 'staging'">
      <div class="bp-stage">
        <div class="bp-label">Nguồn gốc ({{ sourceSchema || 'DB' }})</div>
        <div class="bp-pill-row">
          <span v-for="t in (selectedTables || [])" :key="t" class="bp-box src">{{ t }}</span>
          <span v-if="!selectedTables?.length" class="muted">Chưa chọn bảng nguồn nào</span>
        </div>
      </div>

      <div class="bp-arrow">
        <span>↓</span>
        <span class="bp-rule">
          {{ normalizeSnake ? 'Chuẩn hóa snake_case' : 'Giữ tên gốc' }}
          <template v-if="addPkTests"> · PK tests</template>
          <template v-if="autoDedup"> · Loại trùng (Dedup)</template>
          <template v-if="detectSoftDelete"> · Soft Delete</template>
        </span>
      </div>

      <div class="bp-stage">
        <div class="bp-label">Bảng Staging sẽ tạo ({{ selectedTables?.length || 0 }})</div>
        <div class="bp-pill-row">
          <span v-for="t in (selectedTables || [])" :key="`stg-${t}`" class="bp-box stg">
            stg_{{ sourceName || 'raw' }}__{{ t.toLowerCase() }}
          </span>
        </div>
      </div>
    </template>

    <!-- DIMENSION BLUEPRINT -->
    <template v-else-if="mode === 'dimension'">
      <div v-if="!dimStaging" class="muted bp-empty">
        Chọn bảng Staging ở bước 1 để thấy sơ đồ lắp ghép Dimension trực quan.
      </div>
      <template v-else>
        <div class="bp-inputs">
          <div class="bp-node stg">
            <small>Bảng chính</small>
            <strong>{{ dimStaging }}</strong>
          </div>
          <template v-for="(j, ji) in (dimJoins || []).filter((x) => x.model)" :key="ji">
            <div class="bp-join-badge">
              LEFT JOIN ({{ leftTag(j, dimJoins) }} → #{{ ji + 1 }})
              <code>{{ j.left_col }} = {{ j.right_col }}</code>
              <code v-for="(ep, ei) in (j.extra_on || [])" :key="ei">AND {{ ep.left_col }} = {{ ep.right_col }}</code>
              <code v-if="j.constant_col && j.constant_value">{{ j.constant_col }}='{{ j.constant_value }}'</code>
            </div>
            <div class="bp-node stg">
              <small>Bảng phụ #{{ ji + 1 }}</small>
              <strong>{{ j.model }}</strong>
            </div>
          </template>
        </div>

        <div class="bp-arrow"><span>↓</span><span class="bp-rule">Sinh khóa kỹ thuật (Surrogate Key)</span></div>

        <div class="bp-output dim">
          <div class="bp-out-head">
            <strong>{{ dimName || 'dim_entity' }}</strong>
            <span class="badge badge-success">{{ dimScd2 ? 'Dimension · SCD Type 2' : 'Dimension' }}</span>
          </div>
          <div class="bp-cols">
            <span class="col-tag sk">🔑 {{ (dimName || 'dim_entity').replace(/^dim_/, '') }}_sk</span>
            <span v-if="dimBks?.length" class="col-tag key">📌 {{ dimBks.join(' + ') }}</span>
            <span v-for="c in (dimAttrs || [])" :key="c" class="col-tag">{{ c }}</span>
            <span v-for="c in (dimJoins || []).flatMap((x) => x.attributes || [])" :key="`j-${c}`" class="col-tag joined">+ {{ c }}</span>
            <span v-if="dimScd2" class="col-tag date">🕰️ valid_from · valid_to · is_current</span>
            <span v-if="dimUnknownRow" class="col-tag sk">+ Unknown (-1)</span>
          </div>
        </div>
      </template>
    </template>

    <!-- FACT BLUEPRINT -->
    <template v-else>
      <div v-if="!fctStaging" class="muted bp-empty">
        Chọn bảng Staging giao dịch ở bước 1 để thấy sơ đồ Star Schema trực quan.
      </div>
      <template v-else>
        <div class="bp-inputs">
          <div class="bp-node stg">
            <small>Giao dịch chính</small>
            <strong>{{ fctStaging }}</strong>
          </div>
          <template v-for="(j, ji) in (fctJoins || []).filter((x) => x.model)" :key="ji">
            <div class="bp-join-badge">
              LEFT JOIN ({{ leftTag(j, fctJoins) }} → #{{ ji + 1 }})
              <code>{{ j.left_col }} = {{ j.right_col }}</code>
              <code v-for="(ep, ei) in (j.extra_on || [])" :key="ei">AND {{ ep.left_col }} = {{ ep.right_col }}</code>
              <code v-if="j.constant_col && j.constant_value">{{ j.constant_col }}='{{ j.constant_value }}'</code>
            </div>
            <div class="bp-node stg">
              <small>Staging phụ #{{ ji + 1 }}</small>
              <strong>{{ j.model }}</strong>
            </div>
          </template>
        </div>

        <template v-if="fctLookups && fctLookups.length > 0">
          <div class="bp-arrow"><span>↓</span><span class="bp-rule">Nối lấy khóa kỹ thuật từ Dimension</span></div>
          <div class="bp-inputs">
            <div v-for="(lk, i) in fctLookups" :key="i" class="bp-node dim">
              <small>
                {{ lk.fact_fk }} = {{ lk.dim_key }}
                <template v-if="lk.constant_col && lk.constant_value">
                  · {{ lk.constant_col }}='{{ lk.constant_value }}'
                </template>
              </small>
              <strong>{{ lk.dim_model }}</strong>
            </div>
          </div>
        </template>

        <div class="bp-arrow">
          <span>↓</span>
          <span class="bp-rule">
            Bảng sự kiện / chỉ số đầu ra
            <template v-if="fctCoalesceUnknown && fctLookups?.length"> · Orphan → '-1'</template>
          </span>
        </div>

        <div class="bp-output fct">
          <div class="bp-out-head">
            <strong>{{ fctName || 'fct_events' }}</strong>
            <span class="badge badge-warning">
              {{ fctIncremental ? `Fact · Incremental (${fctIncrCol || 'updated_at'})` : 'Fact' }}
            </span>
          </div>
          <div class="bp-cols">
            <span v-if="fctGrains?.length" class="col-tag key">📌 Grain: {{ fctGrains.join(' + ') }}</span>
            <span v-for="(lk, i) in (fctLookups || [])" :key="`sk-${i}`" class="col-tag sk">
              🔗 {{ lk.output_alias || lk.dim_sk }}
            </span>
            <span v-if="fctEventDate" class="col-tag date">📅 {{ fctEventDate }}</span>
            <span v-if="fctIsFactless && !(fctMeasures?.length)" class="col-tag measure">📊 event_count = 1 (Factless)</span>
            <span v-for="m in (fctMeasures || [])" :key="m" class="col-tag measure">📊 {{ m }}</span>
            <span v-for="c in (fctJoins || []).flatMap((x) => x.attributes || [])" :key="`fj-${c}`" class="col-tag joined">+ {{ c }}</span>
          </div>
        </div>
      </template>
    </template>
  </div>
</template>

<style scoped>
.bp-root {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.bp-empty {
  padding: 14px;
  border: 1px dashed var(--border);
  border-radius: var(--radius-sm);
  text-align: center;
}
.bp-stage {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.bp-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-muted);
  text-transform: uppercase;
  letter-spacing: 0.03em;
}
.bp-pill-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.bp-box {
  padding: 5px 9px;
  border-radius: 6px;
  font-size: 12.5px;
  font-weight: 600;
  border: 1px solid var(--border);
}
.bp-box.src {
  background: var(--surface-2);
  border-left: 3px solid #64748b;
}
.bp-box.stg {
  background: var(--accent-soft);
  color: var(--accent);
  border-color: var(--accent);
}
.bp-inputs {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.bp-node {
  padding: 8px 11px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.bp-node small {
  font-size: 11px;
  color: var(--text-muted);
}
.bp-node strong {
  font-size: 13px;
}
.bp-node.stg {
  border-left: 4px solid #2563eb;
}
.bp-node.dim {
  border-left: 4px solid #16a34a;
}
.bp-join-badge {
  display: inline-flex;
  flex-direction: column;
  align-items: center;
  font-size: 11px;
  font-weight: 700;
  color: var(--accent);
  padding: 4px 8px;
  border-radius: 6px;
  background: var(--accent-soft);
}
.bp-arrow {
  display: flex;
  align-items: center;
  gap: 8px;
  padding-left: 10px;
  color: var(--text-muted);
  font-size: 14px;
  font-weight: 700;
}
.bp-rule {
  font-size: 12px;
  font-weight: 500;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--surface-2);
}
.bp-output {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px;
  background: var(--surface-2);
}
.bp-output.dim {
  border-left: 4px solid #16a34a;
}
.bp-output.fct {
  border-left: 4px solid #d97706;
}
.bp-out-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}
.bp-cols {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.col-tag {
  font-size: 12px;
  padding: 3px 8px;
  border-radius: 5px;
  background: var(--surface);
  border: 1px solid var(--border);
}
.col-tag.sk {
  background: var(--accent-soft);
  color: var(--accent);
  border-color: var(--accent);
  font-weight: 600;
}
.col-tag.key {
  background: var(--success-soft);
  color: var(--success);
  border-color: var(--success);
  font-weight: 600;
}
.col-tag.measure {
  background: var(--warning-soft);
  color: var(--warning);
  border-color: var(--warning);
  font-weight: 600;
}
.col-tag.date {
  background: var(--accent-soft);
  color: var(--text);
}
.col-tag.joined {
  border-style: dashed;
}
</style>
