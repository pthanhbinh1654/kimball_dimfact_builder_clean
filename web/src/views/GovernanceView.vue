<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import {
  fetchModelGraph,
  fetchModelImpact,
  fetchColumnLineage,
  fetchSemanticRegistry,
  saveSemanticMetrics,
  fetchMetadata,
  refreshMetadata,
  fetchDataDictionary,
  generateDocsArtifacts,
} from '@/api'
import type {
  ModelGraphData,
  ModelImpactData,
  ColumnLineageData,
  SemanticMetric,
  SemanticRegistryData,
  MetadataStore,
  DocsGenerateResponse,
} from '@/types'

const graph = ref<ModelGraphData | null>(null)
const graphLoading = ref(false)
const graphError = ref('')

const selectedModel = ref('')
const impact = ref<ModelImpactData | null>(null)
const impactLoading = ref(false)
const impactError = ref('')

const lineage = ref<ColumnLineageData | null>(null)
const lineageLoading = ref(false)
const lineageError = ref('')
const lineageDeep = ref(true)
const lineageMaxDepth = ref(5)

const semantic = ref<SemanticRegistryData | null>(null)
const semanticLoading = ref(false)
const semanticError = ref('')
const semanticMsg = ref('')
const metricsLocal = ref<SemanticMetric[]>([])
const editingMetricIndex = ref<number | null>(null)
const metricForm = ref<SemanticMetric>({
  name: '',
  sql: '',
  description: '',
  dimensions: [],
  owner: '',
  tags: [],
})
const metricDimensionsInput = ref('')
const metricTagsInput = ref('')

const metadata = ref<MetadataStore | null>(null)
const metadataLoading = ref(false)
const metadataError = ref('')
const metadataMsg = ref('')

const dictionaryMarkdown = ref('')
const dictionaryLoading = ref(false)
const docsRun = ref<DocsGenerateResponse | null>(null)
const docsLoading = ref(false)
const docsError = ref('')

const modelOptions = computed(() => {
  if (!graph.value?.nodes?.length) return []
  return graph.value.nodes
    .map((n) => n.id)
    .filter((id) => !id.startsWith('source:'))
    .sort((a, b) => a.localeCompare(b))
})

const graphSummary = computed(() => graph.value?.summary ?? {})

const hasGraphCycles = computed(() => (graphSummary.value.cycle_count ?? 0) > 0)

const metadataSummary = computed(() => {
  const m = metadata.value
  return {
    modelCount: m?.models?.length ?? 0,
    relationshipCount: m?.relationships?.length ?? 0,
    metricsCount: m?.metrics?.length ?? 0,
    testCount: m?.tests?.total ?? 0,
    generatedAt: m?.generated_at ?? '',
  }
})

function parseCsv(text: string): string[] {
  return text
    .split(',')
    .map((x) => x.trim())
    .filter(Boolean)
}

function hydrateMetricForm(metric?: SemanticMetric) {
  const m = metric ?? {
    name: '',
    sql: '',
    description: '',
    dimensions: [],
    owner: '',
    tags: [],
  }
  metricForm.value = {
    name: m.name,
    sql: m.sql,
    description: m.description ?? '',
    dimensions: [...(m.dimensions ?? [])],
    owner: m.owner ?? '',
    tags: [...(m.tags ?? [])],
  }
  metricDimensionsInput.value = (m.dimensions ?? []).join(', ')
  metricTagsInput.value = (m.tags ?? []).join(', ')
}

async function loadGraph() {
  graphLoading.value = true
  graphError.value = ''
  try {
    const { data } = await fetchModelGraph()
    graph.value = data
    if (!selectedModel.value && modelOptions.value.length) {
      const firstModel = modelOptions.value[0]
      if (firstModel) selectedModel.value = firstModel
    }
  } catch (e: unknown) {
    graphError.value = e instanceof Error ? e.message : 'Không tải được model graph'
  } finally {
    graphLoading.value = false
  }
}

async function loadImpact() {
  if (!selectedModel.value) return
  impactLoading.value = true
  impactError.value = ''
  try {
    const { data } = await fetchModelImpact(selectedModel.value)
    impact.value = data
  } catch (e: unknown) {
    impactError.value = e instanceof Error ? e.message : 'Không tải được impact'
  } finally {
    impactLoading.value = false
  }
}

async function loadLineage() {
  if (!selectedModel.value) return
  lineageLoading.value = true
  lineageError.value = ''
  try {
    const { data } = await fetchColumnLineage({
      model: selectedModel.value,
      deep: lineageDeep.value,
      max_depth: lineageMaxDepth.value,
    })
    lineage.value = data
  } catch (e: unknown) {
    lineageError.value = e instanceof Error ? e.message : 'Không tải được column lineage'
  } finally {
    lineageLoading.value = false
  }
}

async function loadSemanticRegistry() {
  semanticLoading.value = true
  semanticError.value = ''
  try {
    const { data } = await fetchSemanticRegistry()
    semantic.value = data
    metricsLocal.value = [...(data.metrics ?? [])]
  } catch (e: unknown) {
    semanticError.value = e instanceof Error ? e.message : 'Không tải được semantic registry'
  } finally {
    semanticLoading.value = false
  }
}

function applyMetricDraft() {
  const name = metricForm.value.name.trim()
  const sql = metricForm.value.sql.trim()
  if (!name || !sql) {
    semanticMsg.value = '⚠️ Metric cần có name và SQL expression.'
    return
  }
  const metric: SemanticMetric = {
    name,
    sql,
    description: metricForm.value.description?.trim() || undefined,
    owner: metricForm.value.owner?.trim() || undefined,
    dimensions: parseCsv(metricDimensionsInput.value),
    tags: parseCsv(metricTagsInput.value),
  }

  if (editingMetricIndex.value === null) {
    metricsLocal.value = [...metricsLocal.value, metric]
    semanticMsg.value = '✅ Đã thêm metric vào danh sách cục bộ.'
  } else {
    const next = [...metricsLocal.value]
    next.splice(editingMetricIndex.value, 1, metric)
    metricsLocal.value = next
    semanticMsg.value = '✅ Đã cập nhật metric.'
  }

  editingMetricIndex.value = null
  hydrateMetricForm()
}

function editMetric(index: number) {
  const metric = metricsLocal.value[index]
  if (!metric) return
  editingMetricIndex.value = index
  hydrateMetricForm(metric)
}

function removeMetric(index: number) {
  const next = [...metricsLocal.value]
  next.splice(index, 1)
  metricsLocal.value = next
  if (editingMetricIndex.value === index) {
    editingMetricIndex.value = null
    hydrateMetricForm()
  }
  semanticMsg.value = '🗑️ Đã xoá metric khỏi danh sách cục bộ.'
}

async function persistMetrics() {
  semanticLoading.value = true
  semanticError.value = ''
  try {
    const { data } = await saveSemanticMetrics(metricsLocal.value)
    semanticMsg.value = `✅ Đã lưu ${data.count} metrics vào semantic registry.`
    await loadSemanticRegistry()
  } catch (e: unknown) {
    semanticError.value = e instanceof Error ? e.message : 'Không lưu được semantic metrics'
  } finally {
    semanticLoading.value = false
  }
}

async function loadMetadataSnapshot() {
  metadataLoading.value = true
  metadataError.value = ''
  try {
    const { data } = await fetchMetadata()
    metadata.value = data.metadata
  } catch (e: unknown) {
    metadataError.value = e instanceof Error ? e.message : 'Không tải được metadata snapshot'
  } finally {
    metadataLoading.value = false
  }
}

async function refreshMetadataSnapshot() {
  metadataLoading.value = true
  metadataError.value = ''
  metadataMsg.value = ''
  try {
    const { data } = await refreshMetadata()
    metadataMsg.value = `✅ Metadata refreshed: ${data.model_count ?? 0} models, ${data.relationship_count ?? 0} relationships.`
    await loadMetadataSnapshot()
  } catch (e: unknown) {
    metadataError.value = e instanceof Error ? e.message : 'Không refresh được metadata snapshot'
  } finally {
    metadataLoading.value = false
  }
}

async function generateDictionary() {
  dictionaryLoading.value = true
  docsError.value = ''
  try {
    const { data } = await fetchDataDictionary()
    dictionaryMarkdown.value = data.markdown
    metadataMsg.value = `✅ Data dictionary generated tại: ${data.path}`
  } catch (e: unknown) {
    docsError.value = e instanceof Error ? e.message : 'Không tạo được data dictionary'
  } finally {
    dictionaryLoading.value = false
  }
}

async function generateDocs() {
  docsLoading.value = true
  docsError.value = ''
  try {
    const { data } = await generateDocsArtifacts({
      dbt: true,
      lineage_html: true,
      data_dictionary: true,
    })
    docsRun.value = data
  } catch (e: unknown) {
    docsError.value = e instanceof Error ? e.message : 'Không generate được tài liệu'
  } finally {
    docsLoading.value = false
  }
}

onMounted(async () => {
  await Promise.all([
    loadGraph(),
    loadSemanticRegistry(),
    loadMetadataSnapshot(),
  ])
})
</script>

<template>
  <div class="governance-view">
    <header class="page-hdr">
      <div>
        <h1>Governance & Platform Controls</h1>
        <p>Quản lý semantic layer, metadata store, lineage và tài liệu vận hành.</p>
      </div>
    </header>

    <div class="card">
      <div class="section-title-row">
        <h2>🕸️ Canonical Model Graph</h2>
        <button class="btn btn-outline btn-sm" :disabled="graphLoading" @click="loadGraph">
          {{ graphLoading ? '⏳ Đang tải…' : '🔄 Làm mới graph' }}
        </button>
      </div>

      <p v-if="graphError" class="error-text">⚠️ {{ graphError }}</p>

      <div v-if="graph" class="chip-row">
        <span class="badge badge-info">Nodes: {{ graphSummary.node_count ?? 0 }}</span>
        <span class="badge badge-info">Edges: {{ graphSummary.edge_count ?? 0 }}</span>
        <span class="badge badge-info">Models: {{ graphSummary.model_count ?? 0 }}</span>
        <span class="badge" :class="hasGraphCycles ? 'badge-warning' : 'badge-success'">
          Cycles: {{ graphSummary.cycle_count ?? 0 }}
        </span>
      </div>

      <div v-if="graph?.cycles?.length" class="cycle-list mt12">
        <div class="small-label">Detected cycles</div>
        <div class="cycle-item" v-for="(cycle, idx) in graph.cycles" :key="`cycle-${idx}`">
          <code>{{ cycle.join(' → ') }}</code>
        </div>
      </div>

      <div class="impact-panel mt12">
        <label for="gov-model-select" class="small-label block-label">Impact Explorer</label>
        <div class="impact-controls">
          <select id="gov-model-select" v-model="selectedModel" name="selected_model" class="model-select">
            <option value="">-- Chọn model --</option>
            <option v-for="m in modelOptions" :key="m" :value="m">{{ m }}</option>
          </select>
          <button type="button" class="btn btn-outline btn-sm" :disabled="impactLoading || !selectedModel" @click="loadImpact">
            {{ impactLoading ? '⏳' : '📍 Impact' }}
          </button>
          <button type="button" class="btn btn-outline btn-sm" :disabled="lineageLoading || !selectedModel" @click="loadLineage">
            {{ lineageLoading ? '⏳' : '🧬 Column lineage' }}
          </button>
        </div>

        <p v-if="impactError" class="error-text">⚠️ {{ impactError }}</p>
        <div v-if="impact?.exists" class="impact-grid mt8">
          <div class="impact-box">
            <div class="small-label">Upstream ({{ impact.upstream_count ?? impact.upstream.length }})</div>
            <div class="chip-wrap">
              <span v-for="u in impact.upstream" :key="`up-${u}`" class="run-chip">{{ u }}</span>
              <span v-if="!impact.upstream.length" class="muted">Không có upstream</span>
            </div>
          </div>
          <div class="impact-box">
            <div class="small-label">Downstream ({{ impact.downstream_count ?? impact.downstream.length }})</div>
            <div class="chip-wrap">
              <span v-for="d in impact.downstream" :key="`down-${d}`" class="run-chip">{{ d }}</span>
              <span v-if="!impact.downstream.length" class="muted">Không có downstream</span>
            </div>
          </div>
        </div>
      </div>

      <div class="lineage-panel mt12">
        <div class="lineage-toolbar">
          <div class="small-label" style="margin-bottom: 0">Column-level lineage</div>
          <label for="gov-lineage-deep" class="checkbox-label">
            <input id="gov-lineage-deep" v-model="lineageDeep" name="lineage_deep" type="checkbox" />
            Deep mode
          </label>
          <label for="gov-lineage-depth" class="inline-label">
            Max depth
            <input
              id="gov-lineage-depth"
              v-model.number="lineageMaxDepth"
              name="lineage_max_depth"
              type="number"
              min="1"
              max="12"
            />
          </label>
        </div>

        <p v-if="lineageError" class="error-text">⚠️ {{ lineageError }}</p>
        <div v-if="lineage?.mappings?.length" class="lineage-mapping-table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>Output</th>
                <th>Expression</th>
                <th>Inputs</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="m in lineage.mappings.slice(0, 30)" :key="m.output_column">
                <td><code>{{ m.output_column }}</code></td>
                <td><code class="expr-code">{{ m.expression }}</code></td>
                <td>
                  <span v-for="i in m.inputs" :key="`${m.output_column}-${i.upstream}-${i.column}`" class="run-chip">
                    {{ i.upstream }}.{{ i.column }}
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-else-if="lineage && !lineageError" class="muted mt8">Chưa có mapping cột cho model này.</p>

        <div v-if="lineage?.chains?.length" class="chains-wrap mt8">
          <div class="small-label">Transitive chains</div>
          <div class="chain-row" v-for="(chain, idx) in lineage.chains.slice(0, 25)" :key="`chain-${idx}`">
            <code>{{ chain.map((n) => `${n.model}.${n.column}`).join(' → ') }}</code>
          </div>
        </div>
      </div>
    </div>

    <div class="card mt12">
      <div class="section-title-row">
        <h2>📐 Semantic Layer Registry</h2>
        <button class="btn btn-outline btn-sm" :disabled="semanticLoading" @click="loadSemanticRegistry">
          {{ semanticLoading ? '⏳ Đang tải…' : '🔄 Làm mới semantic' }}
        </button>
      </div>

      <p v-if="semanticError" class="error-text">⚠️ {{ semanticError }}</p>
      <p v-if="semanticMsg" class="ok-text">{{ semanticMsg }}</p>

      <div v-if="semantic" class="chip-row">
        <span class="badge badge-info">Dimensions: {{ semantic.dimensions.length }}</span>
        <span class="badge badge-info">Facts: {{ semantic.facts.length }}</span>
        <span class="badge badge-info">Metrics: {{ metricsLocal.length }}</span>
      </div>

      <form class="metric-form mt12" @submit.prevent="applyMetricDraft">
        <div class="form-grid">
          <div class="form-group">
            <label for="metric-name">Metric name</label>
            <input id="metric-name" v-model="metricForm.name" name="metric_name" placeholder="gross_revenue" />
          </div>
          <div class="form-group">
            <label for="metric-owner">Owner</label>
            <input id="metric-owner" v-model="metricForm.owner" name="metric_owner" placeholder="data-platform" />
          </div>
          <div class="form-group full-row">
            <label for="metric-sql">SQL expression</label>
            <input id="metric-sql" v-model="metricForm.sql" name="metric_sql" placeholder="sum(amount)" />
          </div>
          <div class="form-group full-row">
            <label for="metric-desc">Description</label>
            <input id="metric-desc" v-model="metricForm.description" name="metric_description" placeholder="Doanh thu gộp theo transaction" />
          </div>
          <div class="form-group">
            <label for="metric-dims">Dimensions (comma-separated)</label>
            <input id="metric-dims" v-model="metricDimensionsInput" name="metric_dimensions" placeholder="date, branch, product" />
          </div>
          <div class="form-group">
            <label for="metric-tags">Tags (comma-separated)</label>
            <input id="metric-tags" v-model="metricTagsInput" name="metric_tags" placeholder="finance, executive" />
          </div>
        </div>

        <div class="actions-row mt8">
          <button type="submit" class="btn btn-outline btn-sm">
            {{ editingMetricIndex === null ? '➕ Thêm metric cục bộ' : '💾 Cập nhật metric' }}
          </button>
          <button type="button" class="btn btn-outline btn-sm" @click="hydrateMetricForm(); editingMetricIndex = null">
            ↺ Reset form
          </button>
          <button type="button" class="btn btn-primary btn-sm" :disabled="semanticLoading" @click="persistMetrics">
            {{ semanticLoading ? '⏳ Đang lưu…' : '📤 Lưu semantic registry' }}
          </button>
        </div>
      </form>

      <div class="metric-list mt12">
        <div v-if="metricsLocal.length" class="table-scroll-wrap">
          <table class="data-table metrics-table">
            <thead>
              <tr>
                <th class="col-name">Name</th>
                <th class="col-sql">SQL</th>
                <th class="col-dims">Dimensions</th>
                <th class="col-tags">Tags</th>
                <th class="col-actions">Actions</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(m, idx) in metricsLocal" :key="`metric-${idx}-${m.name}`">
                <td class="col-name"><strong>{{ m.name }}</strong></td>
                <td class="col-sql"><code class="expr-code">{{ m.sql }}</code></td>
                <td class="col-dims">{{ (m.dimensions ?? []).join(', ') || '—' }}</td>
                <td class="col-tags">{{ (m.tags ?? []).join(', ') || '—' }}</td>
                <td class="col-actions">
                  <div class="action-btns">
                    <button type="button" class="btn-icon" :aria-label="`Sửa metric ${m.name}`" title="Sửa" @click="editMetric(idx)">✏️</button>
                    <button type="button" class="btn-icon" :aria-label="`Xoá metric ${m.name}`" title="Xoá" @click="removeMetric(idx)">🗑️</button>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-else class="muted">Chưa có metric nào.</p>
      </div>
    </div>

    <div class="card mt12">
      <div class="section-title-row">
        <h2>🗂️ Metadata Store & Docs</h2>
        <button class="btn btn-outline btn-sm" :disabled="metadataLoading" @click="loadMetadataSnapshot">
          {{ metadataLoading ? '⏳ Đang tải…' : '🔄 Tải metadata' }}
        </button>
      </div>

      <p v-if="metadataError" class="error-text">⚠️ {{ metadataError }}</p>
      <p v-if="docsError" class="error-text">⚠️ {{ docsError }}</p>
      <p v-if="metadataMsg" class="ok-text">{{ metadataMsg }}</p>

      <div class="chip-row">
        <span class="badge badge-info">Models: {{ metadataSummary.modelCount }}</span>
        <span class="badge badge-info">Relationships: {{ metadataSummary.relationshipCount }}</span>
        <span class="badge badge-info">Metrics: {{ metadataSummary.metricsCount }}</span>
        <span class="badge badge-info">Tests: {{ metadataSummary.testCount }}</span>
        <span class="badge badge-success" v-if="metadataSummary.generatedAt">{{ metadataSummary.generatedAt }}</span>
      </div>

      <div class="actions-row mt12">
        <button class="btn btn-outline btn-sm" :disabled="metadataLoading" @click="refreshMetadataSnapshot">
          {{ metadataLoading ? '⏳' : '♻️ Refresh metadata snapshot' }}
        </button>
        <button class="btn btn-outline btn-sm" :disabled="dictionaryLoading" @click="generateDictionary">
          {{ dictionaryLoading ? '⏳' : '📘 Generate data dictionary' }}
        </button>
        <button class="btn btn-primary btn-sm" :disabled="docsLoading" @click="generateDocs">
          {{ docsLoading ? '⏳' : '🚀 Generate docs artifacts' }}
        </button>
      </div>

      <div v-if="docsRun?.artifacts" class="artifact-list mt12">
        <div class="small-label">Latest docs run artifacts</div>
        <div class="artifact-item" v-for="(artifact, key) in docsRun.artifacts" :key="key">
          <span class="artifact-name">{{ key }}</span>
          <span class="badge" :class="artifact.success ? 'badge-success' : 'badge-error'">
            {{ artifact.success ? 'success' : 'failed' }}
          </span>
        </div>
      </div>

      <details v-if="dictionaryMarkdown" class="dictionary-preview mt12">
        <summary>📄 Data Dictionary preview</summary>
        <pre class="code-block">{{ dictionaryMarkdown }}</pre>
      </details>
    </div>
  </div>
</template>

<style scoped>
.governance-view {
  padding: 24px 0;
  max-width: 1200px;
  width: 100%;
  min-width: 0;
}
.block-label {
  display: block;
}
.page-hdr {
  border-bottom: 4px solid var(--c-primary);
  padding-bottom: .8em;
  margin-bottom: 1.5em;
}
.page-hdr h1 {
  font-size: 1.5em;
  margin-bottom: .1em;
  color: var(--c-text-bold);
}
.page-hdr p {
  color: var(--c-text-muted);
  font-size: .85em;
  margin: 0;
}
.section-title-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.chip-row {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 8px;
}
.mt8 { margin-top: 8px; }
.mt12 { margin-top: 12px; }
.small-label {
  font-size: .72em;
  text-transform: uppercase;
  letter-spacing: .08em;
  color: var(--c-text-muted);
  font-weight: 700;
  margin-bottom: 6px;
}
.error-text {
  color: var(--c-danger);
  font-size: .84em;
  margin: 8px 0 10px;
  font-weight: 500;
}
.ok-text {
  color: var(--c-success);
  font-size: .84em;
  margin: 8px 0 12px;
  font-weight: 500;
}
.model-select {
  min-width: 220px;
  max-width: 100%;
}
.impact-panel,
.lineage-panel {
  border: 1px solid var(--c-border);
  border-radius: 8px;
  padding: 10px;
  background: var(--c-bg-alt);
}
.impact-controls {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
}
.impact-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}
@media (max-width: 900px) {
  .impact-grid {
    grid-template-columns: 1fr;
  }
}
.impact-box {
  border: 1px solid var(--c-border);
  border-radius: 6px;
  background: var(--c-bg-card);
  padding: 8px;
}
.chip-wrap {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.muted {
  color: var(--c-text-muted);
  font-size: .8em;
}
.run-chip {
  background: var(--c-chip-bg);
  color: var(--c-chip-text);
  border: 1px solid var(--c-chip-border);
  border-radius: 10px;
  padding: 1px 7px;
  font-size: .72em;
  font-family: monospace;
}
.cycle-list {
  border: 1px solid var(--c-border);
  border-radius: 8px;
  padding: 10px;
  background: var(--c-bg-alt);
}
.cycle-item {
  padding: 4px 0;
}
.lineage-toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.inline-label {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: .8em;
}
.inline-label input {
  width: 80px;
}
.lineage-mapping-table-wrap {
  max-height: 320px;
  overflow: auto;
}
.expr-code {
  white-space: pre-wrap;
  word-break: break-word;
  font-size: .76em;
}
.chains-wrap {
  border: 1px solid var(--c-border);
  border-radius: 6px;
  background: var(--c-bg-card);
  padding: 8px;
  max-height: 220px;
  overflow-y: auto;
}
.chain-row {
  padding: 4px 0;
  border-bottom: 1px dashed var(--c-border);
}
.chain-row:last-child {
  border-bottom: none;
}
.metric-form {
  border: 1px solid var(--c-border);
  border-radius: 8px;
  padding: 12px;
  background: var(--c-bg-alt);
}
.form-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.form-group.full-row {
  grid-column: span 2;
}
@media (max-width: 820px) {
  .form-grid {
    grid-template-columns: 1fr;
  }
  .form-group.full-row {
    grid-column: span 1;
  }
}
.actions-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.metric-list {
  width: 100%;
  max-width: 100%;
  min-width: 0;
}
.table-scroll-wrap {
  width: 100%;
  max-width: 100%;
  overflow-x: auto;
  max-height: 360px;
  overflow-y: auto;
  border: 1px solid var(--c-border);
  border-radius: 6px;
}
.section-title-row h2 {
  font-size: 1.05em;
  margin-bottom: 0;
}
.metrics-table {
  min-width: 580px;
  width: 100%;
  table-layout: fixed;
}
.metrics-table th {
  white-space: nowrap;
}
.metrics-table .col-name {
  width: 22%;
  word-break: break-word;
  vertical-align: top;
}
.metrics-table .col-sql {
  width: 34%;
  vertical-align: top;
}
.metrics-table .col-sql .expr-code {
  display: block;
  overflow-wrap: anywhere;
  word-break: normal;
  white-space: pre-wrap;
}
.metrics-table .col-dims,
.metrics-table .col-tags {
  width: 15%;
  word-break: break-word;
  vertical-align: top;
}
.metrics-table .col-actions {
  width: 14%;
  min-width: 82px;
  white-space: nowrap;
  vertical-align: top;
}
.action-btns {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.btn-icon {
  background: var(--c-bg-alt);
  border: 1px solid var(--c-border-solid);
  border-radius: 6px;
  padding: 4px 8px;
  cursor: pointer;
}
.btn-icon:hover {
  border-color: var(--c-primary);
}
.artifact-list {
  border: 1px solid var(--c-border);
  border-radius: 8px;
  padding: 8px;
  background: var(--c-bg-alt);
}
.artifact-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 4px 0;
  border-bottom: 1px dashed var(--c-border);
}
.artifact-item:last-child {
  border-bottom: none;
}
.artifact-name {
  font-family: monospace;
  font-size: .84em;
}
.dictionary-preview summary {
  cursor: pointer;
  font-size: .84em;
  color: var(--c-text-muted);
  font-weight: 700;
}
</style>
