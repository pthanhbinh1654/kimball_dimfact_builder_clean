<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { usePipelineStore } from '@/stores/pipeline'
import { useConnectionStore } from '@/stores/connection'
import DbtConsole from '@/components/common/DbtConsole.vue'
import { dbtCompile, testLabWatermarkDebug, testLabReplayRange, testLabStateDiff, testLabIdempotencyCheck } from '@/api'
import type { DbtDiagnostic, TextArtifactPreview } from '@/types'
import axios from 'axios'

const pipeline = usePipelineStore()
const conn = useConnectionStore()
const runTests = ref(true)
const isProductionMode = ref(localStorage.getItem('dimfact_mode') === 'production')

const presets = [
  { label: 'Run Staging (Chạy Staging)', cmd: 'dbt run --select staging' },
  { label: 'Run Dimensions (Chạy Dimension)', cmd: 'dbt run --select dimensions' },
  { label: 'Run Facts (Chạy Fact)', cmd: 'dbt run --select facts' },
  { label: 'Run All (Chạy Tất Cả)', cmd: 'dbt run' },
  { label: 'Kiểm tra (Test)', cmd: 'dbt test' },
]

const customCmd = ref('')
const rerunLoading = ref(false)
const modelScope = ref('')
const compileLoading = ref(false)
const compileError = ref('')
const compiledSql = ref<Array<{ name: string; path: string; content: string; truncated?: boolean }>>([])
const yamlPreview = ref<{ schema: TextArtifactPreview | null; sources: TextArtifactPreview | null }>({
  schema: null,
  sources: null,
})
const compileDiagnostics = ref<DbtDiagnostic[]>([])
const testLabLoading = ref(false)
const testLabError = ref('')
const watermarkRows = ref<any[]>([])
const baselineRows = ref<any[]>([])
const stateDiff = ref<any | null>(null)
const idempotencyResult = ref<any | null>(null)
const replayResult = ref<any | null>(null)
const testLabModel = ref('')
const testLabContext = ref<'staging' | 'dimension' | 'fact'>('dimension')
const testLabPipelineName = ref('')
const replayFromFile = ref('')
const replayFromPos = ref('')
const replayToFile = ref('')
const replayToPos = ref('')

const consoleLines = computed(() => {
  if (!pipeline.log?.stdout) return []
  return pipeline.log.stdout.split('\n')
})

const diagnostics = computed(() => {
  if (pipeline.log?.diagnostics?.length) {
    return pipeline.log.diagnostics
  }
  return compileDiagnostics.value
})

function clearCompilePreview() {
  compileError.value = ''
  compiledSql.value = []
  compileDiagnostics.value = []
  yamlPreview.value = { schema: null, sources: null }
}

function runPreset(cmd: string) {
  clearCompilePreview()
  pipeline.run(cmd, runTests.value)
}

function runCustom() {
  if (customCmd.value.trim()) {
    clearCompilePreview()
    pipeline.run(customCmd.value.trim(), runTests.value)
  }
}

function runSelectedModel() {
  if (!modelScope.value.trim()) return
  clearCompilePreview()
  pipeline.runModel(modelScope.value.trim(), runTests.value)
}

function testSelectedModel() {
  if (!modelScope.value.trim()) return
  clearCompilePreview()
  pipeline.testModel(modelScope.value.trim())
}

async function compileSelectedModel() {
  const model = modelScope.value.trim()
  if (!model) return
  compileLoading.value = true
  compileError.value = ''
  compiledSql.value = []
  compileDiagnostics.value = []
  yamlPreview.value = { schema: null, sources: null }
  try {
    const { data } = await dbtCompile({ model })
    compiledSql.value = data.compiled_sql ?? []
    compileDiagnostics.value = data.diagnostics ?? []
    yamlPreview.value = {
      schema: data.yaml_preview?.schema ?? null,
      sources: data.yaml_preview?.sources ?? null,
    }
    if (!data.success) {
      compileError.value = data.error ?? data.error_excerpt ?? 'dbt compile failed'
    }
  } catch (e: any) {
    compileError.value = e.response?.data?.error ?? e.message ?? 'dbt compile failed'
  } finally {
    compileLoading.value = false
  }
}

// Lineage data
const lineage = ref<{
  staging: string[]
  dimensions: string[]
  facts: string[]
  table_count: number
  nodes?: Array<{ id: string; label: string; kind: string }>
  edges?: Array<{ from: string; to: string; type: string }>
  summary?: { node_count?: number; edge_count?: number; model_count?: number }
} | null>(null)
const lineageLoading = ref(false)
const lineageError = ref('')

const hasLineageModels = computed(() => {
  if (!lineage.value) return false
  return (
    (lineage.value.staging?.length ?? 0) +
      (lineage.value.dimensions?.length ?? 0) +
      (lineage.value.facts?.length ?? 0) >
    0
  )
})

async function loadLineage() {
  lineageLoading.value = true
  lineageError.value = ''
  try {
    const res = await axios.get('/api/lineage')
    lineage.value = res.data
  } catch (e: any) {
    lineage.value = null
    lineageError.value = e.response?.data?.error ?? e.message ?? 'Không tải được lineage. Kiểm tra kết nối backend.'
  } finally {
    lineageLoading.value = false
  }
}

onMounted(() => {
  conn.checkStatus()
  loadLineage()
})

async function rerunFailedModels() {
  const runId = pipeline.log?.run_id || pipeline.runId
  if (!runId) return
  rerunLoading.value = true
  try {
    await pipeline.rerunFailed(runId)
  } finally {
    rerunLoading.value = false
  }
}

function setMode(mode: 'production' | 'development') {
  localStorage.setItem('dimfact_mode', mode)
  isProductionMode.value = mode === 'production'
}

async function loadWatermarks() {
  testLabLoading.value = true
  testLabError.value = ''
  try {
    const { data } = await testLabWatermarkDebug({
      pipeline_name: testLabPipelineName.value.trim() || undefined,
      limit: 200,
    })
    watermarkRows.value = data.rows || []
  } catch (e: any) {
    testLabError.value = e.response?.data?.error ?? e.message ?? 'Không tải được watermark'
  } finally {
    testLabLoading.value = false
  }
}

function captureBaseline() {
  baselineRows.value = (watermarkRows.value || []).map((r: any) => ({
    pipeline_name: r.pipeline_name,
    last_log_file: r.last_log_file,
    last_log_pos: r.last_log_pos,
  }))
}

async function runStateDiff() {
  testLabLoading.value = true
  testLabError.value = ''
  stateDiff.value = null
  try {
    const { data } = await testLabStateDiff({
      pipeline_name: testLabPipelineName.value.trim() || undefined,
      baseline_rows: baselineRows.value,
      limit: 500,
    })
    stateDiff.value = data
    watermarkRows.value = data.current_rows || watermarkRows.value
  } catch (e: any) {
    testLabError.value = e.response?.data?.error ?? e.message ?? 'State diff failed'
  } finally {
    testLabLoading.value = false
  }
}

async function runReplayRange() {
  if (!testLabModel.value.trim()) return
  if (!replayFromFile.value || !replayFromPos.value || !replayToFile.value || !replayToPos.value) {
    testLabError.value = 'Thiếu replay from/to (file,pos)'
    return
  }
  testLabLoading.value = true
  testLabError.value = ''
  replayResult.value = null
  try {
    const { data } = await testLabReplayRange({
      select: testLabModel.value.trim(),
      context: testLabContext.value,
      from_log_file: Number(replayFromFile.value),
      from_log_pos: Number(replayFromPos.value),
      to_log_file: Number(replayToFile.value),
      to_log_pos: Number(replayToPos.value),
    })
    replayResult.value = data
    await loadWatermarks()
  } catch (e: any) {
    testLabError.value = e.response?.data?.error ?? e.message ?? 'Replay range failed'
  } finally {
    testLabLoading.value = false
  }
}

async function runIdempotencyCheck() {
  if (!testLabModel.value.trim()) return
  testLabLoading.value = true
  testLabError.value = ''
  idempotencyResult.value = null
  try {
    const payload: Record<string, unknown> = {
      select: testLabModel.value.trim(),
      context: testLabContext.value,
      pipeline_name: testLabPipelineName.value.trim() || undefined,
      limit: 500,
    }
    if (replayFromFile.value && replayFromPos.value) {
      payload.from_log_file = Number(replayFromFile.value)
      payload.from_log_pos = Number(replayFromPos.value)
    }
    if (replayToFile.value && replayToPos.value) {
      payload.to_log_file = Number(replayToFile.value)
      payload.to_log_pos = Number(replayToPos.value)
    }
    const { data } = await testLabIdempotencyCheck(payload)
    idempotencyResult.value = data
    await loadWatermarks()
  } catch (e: any) {
    testLabError.value = e.response?.data?.error ?? e.message ?? 'Idempotency check failed'
  } finally {
    testLabLoading.value = false
  }
}
</script>

<template>
  <div class="pipeline-view">

    <!-- Tiêu đề -->
    <header class="page-hdr">
      <div>
        <h1>Pipeline Runner</h1>
        <p>Thực thi dbt models, xem log theo thời gian thực và kiểm tra kết quả.</p>
      </div>
    </header>

    <!-- Lineage DAG -->
    <div class="card mt12">
      <div class="step-header" style="display:flex;align-items:center;justify-content:space-between">
        <span>📊 Lineage DAG — Luồng Dữ Liệu</span>
        <button class="btn btn-outline btn-sm" @click="loadLineage" :disabled="lineageLoading">
          {{ lineageLoading ? '⏳...' : '🔄 Làm mới' }}
        </button>
      </div>
      <div v-if="lineage" class="lineage-dag">
        <div class="dag-col">
          <div class="dag-layer-label">💾 Nguồn</div>
          <div class="dag-layer-count">{{ lineage.table_count }} bảng DB</div>
        </div>
        <div class="dag-arrow">→</div>
        <div class="dag-col">
          <div class="dag-layer-label">📄 Staging</div>
          <div class="dag-items">
            <span v-if="!lineage.staging.length" class="dag-empty">Chưa có</span>
            <span v-for="m in lineage.staging" :key="m" class="dag-chip staging">{{ m }}</span>
          </div>
          <div class="dag-layer-count">{{ lineage.staging.length }} model</div>
        </div>
        <div class="dag-arrow">→</div>
        <div class="dag-col">
          <div class="dag-layer-label">🏛️ Dimension</div>
          <div class="dag-items">
            <span v-if="!lineage.dimensions.length" class="dag-empty">Chưa có</span>
            <span v-for="m in lineage.dimensions" :key="m" class="dag-chip dim">{{ m }}</span>
          </div>
          <div class="dag-layer-count">{{ lineage.dimensions.length }} model</div>
        </div>
        <div class="dag-arrow">→</div>
        <div class="dag-col">
          <div class="dag-layer-label">📊 Fact</div>
          <div class="dag-items">
            <span v-if="!lineage.facts.length" class="dag-empty">Chưa có</span>
            <span v-for="m in lineage.facts" :key="m" class="dag-chip fact">{{ m }}</span>
          </div>
          <div class="dag-layer-count">{{ lineage.facts.length }} model</div>
        </div>
      </div>
      <div v-if="lineage?.summary" class="lineage-summary">
        <span class="badge badge-info">Nodes: {{ lineage.summary.node_count ?? 0 }}</span>
        <span class="badge badge-info">Edges: {{ lineage.summary.edge_count ?? 0 }}</span>
        <span class="badge badge-info">Models: {{ lineage.summary.model_count ?? 0 }}</span>
      </div>
      <div v-if="lineage?.edges?.length" class="lineage-edge-list mt8">
        <div class="lineage-edge-header">Top dependencies</div>
        <div class="lineage-edge-row" v-for="e in lineage.edges.slice(0, 12)" :key="`${e.from}-${e.to}-${e.type}`">
          <code>{{ e.from }}</code>
          <span class="dag-arrow-inline">→</span>
          <code>{{ e.to }}</code>
          <span class="lineage-edge-type">{{ e.type }}</span>
        </div>
      </div>
      <div v-else-if="lineageLoading" class="lineage-loading">⏳ Đang tải lineage…</div>
      <div v-else-if="lineageError" class="error-text">⚠️ {{ lineageError }}</div>
      <div v-else-if="lineage && !hasLineageModels" class="lineage-empty">
        Chưa có model dbt nào trong dự án. Hãy tạo Staging, Dimension hoặc Fact để hiển thị biểu đồ Lineage.
      </div>
      <div v-else-if="lineage" class="lineage-empty">
        Đã tìm thấy model dbt nhưng chưa có quan hệ phụ thuộc (edges) giữa các tầng.
      </div>
    </div>

    <!-- Nút chạy nhanh -->
    <div class="card mt12">
      <div class="step-header step-header-between">
        <span>⚡ Chạy Nhanh</span>
        <div class="status-badges">
          <span :class="['badge', isProductionMode ? 'badge-warning' : 'badge-info']">
            {{ isProductionMode ? 'Production mode' : 'Development mode' }}
          </span>
          <button type="button" class="btn btn-outline btn-sm" @click="setMode(isProductionMode ? 'development' : 'production')">
            {{ isProductionMode ? 'Mở full controls' : 'Giảm nút run dbt' }}
          </button>
        </div>
      </div>
      <div v-if="!conn.connected" class="disconnected-hint">
        ℹ️ Chưa kết nối database — các nút thực thi dbt đang tạm khóa. Hãy kết nối PostgreSQL trên trang <router-link to="/dashboard">Dashboard</router-link> trước khi chạy pipeline.
      </div>
      <p v-if="isProductionMode" class="lineage-empty">
        Production mode bật: ẩn các nút chạy tổng quát để giảm thao tác rủi ro. Hãy chạy theo model cụ thể hoặc dùng Test Lab.
      </p>
      <template v-else>
      <div class="run-buttons">
        <button
          v-for="p in presets"
          :key="p.cmd"
          type="button"
          class="btn btn-primary"
          :disabled="pipeline.running || !conn.connected"
          :title="!conn.connected ? 'Kết nối database trên Dashboard để chạy dbt' : p.cmd"
          @click="runPreset(p.cmd)"
        >
          {{ p.label }}
        </button>
      </div>

      <div class="form-group mt12">
        <label for="pipeline-custom-cmd">Lệnh tùy chỉnh (Custom Command)</label>
        <div class="cmd-row">
          <input
            id="pipeline-custom-cmd"
            v-model="customCmd"
            name="custom_cmd"
            placeholder="dbt run --select dim_khach_hang"
            style="flex: 1"
          />
          <button
            type="button"
            class="btn btn-primary"
            :disabled="pipeline.running || !conn.connected || !customCmd.trim()"
            @click="runCustom"
          >
            Thực thi
          </button>
        </div>
      </div>
      </template>

      <div class="form-group mt12">
        <label for="pipeline-model-scope">Chạy theo model cụ thể</label>
        <div class="model-actions">
          <input
            id="pipeline-model-scope"
            v-model="modelScope"
            name="model_scope"
            placeholder="dim_khach_hang hoặc fact_diem_danh"
            style="flex: 1"
          />
          <button
            type="button"
            class="btn btn-primary"
            :disabled="pipeline.running || !conn.connected || !modelScope.trim()"
            @click="runSelectedModel"
          >
            ▶️ Run model
          </button>
          <button
            type="button"
            class="btn btn-outline"
            :disabled="pipeline.running || !conn.connected || !modelScope.trim()"
            @click="testSelectedModel"
          >
            🧪 Test model
          </button>
          <button
            type="button"
            class="btn btn-outline"
            :disabled="compileLoading || pipeline.running || !modelScope.trim()"
            @click="compileSelectedModel"
          >
            {{ compileLoading ? '⏳ Compile…' : '🛠️ Compile + Preview' }}
          </button>
        </div>
      </div>

      <label for="pipeline-run-tests" class="checkbox-label mt8">
        <input id="pipeline-run-tests" v-model="runTests" name="run_tests" type="checkbox" />
        Chạy kiểm tra (dbt test) sau khi build xong
      </label>
    </div>

    <!-- Kết quả / Log -->
    <div class="card mt12">
      <div class="output-header">
        <div class="step-header" style="margin-bottom:0">📋 Kết Quả Thực Thi</div>
        <div class="status-badges">
          <span v-if="pipeline.running" class="badge badge-warning">⏳ Đang chạy…</span>
          <span v-else-if="pipeline.log?.status === 'done'" class="badge badge-success">✓ Hoàn thành</span>
          <span v-else-if="pipeline.log?.status === 'error'" class="badge badge-error">✗ Lỗi</span>
          <span v-if="pipeline.log?.batch_id" class="badge badge-info">batch_id: {{ pipeline.log.batch_id }}</span>
        </div>
      </div>

      <DbtConsole :output="consoleLines.join('\n')" :running="pipeline.running" />

      <div v-if="pipeline.log && pipeline.log.status !== 'running'" class="run-summary">
        <span class="badge badge-success">✓ Thành công: {{ pipeline.log.models_passed }}</span>
        <span class="badge badge-error">✗ Lỗi: {{ pipeline.log.models_failed }}</span>
        <button
          v-if="pipeline.log.status === 'error' && pipeline.log.failed_models?.length"
          class="btn btn-outline btn-sm"
          :disabled="rerunLoading || pipeline.running"
          @click="rerunFailedModels"
        >
          {{ rerunLoading ? '⏳ Đang rerun…' : '🔁 Chạy lại models lỗi' }}
        </button>
      </div>

      <div v-if="pipeline.log?.status === 'error' && pipeline.log.error_excerpt" class="error-excerpt mt8">
        <div class="lineage-edge-header">Error excerpt</div>
        <pre>{{ pipeline.log.error_excerpt }}</pre>
      </div>

      <div v-if="pipeline.log?.failed_models?.length" class="failed-models mt8">
        <span class="lineage-edge-header">Failed models:</span>
        <span v-for="m in pipeline.log.failed_models" :key="`failed-${m}`" class="dag-chip fact">{{ m }}</span>
      </div>

      <div v-if="diagnostics.length" class="diagnostics-panel mt8">
        <div class="lineage-edge-header">SQL/Jinja diagnostics</div>
        <div class="diag-row" v-for="(d, idx) in diagnostics" :key="`diag-${idx}-${d.message}`">
          <div class="diag-main">
            <span class="diag-type">{{ d.error_type }}</span>
            <span>{{ d.message }}</span>
          </div>
          <div class="diag-meta">
            <code v-if="d.model">{{ d.model }}</code>
            <code v-if="d.file">{{ d.file }}</code>
            <span v-if="d.line">L{{ d.line }}</span>
            <span v-if="d.column">C{{ d.column }}</span>
          </div>
          <pre v-if="d.snippet">{{ d.snippet }}</pre>
        </div>
      </div>

      <div v-if="compileError" class="error-text mt8">⚠️ {{ compileError }}</div>

      <div v-if="compiledSql.length" class="compiled-preview mt8">
        <div class="lineage-edge-header">Compiled SQL preview</div>
        <details v-for="artifact in compiledSql" :key="artifact.path" class="compiled-item">
          <summary>
            <code>{{ artifact.name }}</code>
            <span class="compiled-path">{{ artifact.path }}</span>
          </summary>
          <pre>{{ artifact.content }}</pre>
        </details>
      </div>

      <div v-if="yamlPreview.schema || yamlPreview.sources" class="compiled-preview mt8">
        <div class="lineage-edge-header">YAML preview</div>
        <details v-if="yamlPreview.schema" class="compiled-item">
          <summary>
            <code>schema.yml</code>
            <span class="compiled-path">{{ yamlPreview.schema.path }}</span>
          </summary>
          <pre>{{ yamlPreview.schema.content }}</pre>
        </details>
        <details v-if="yamlPreview.sources" class="compiled-item">
          <summary>
            <code>sources.yml</code>
            <span class="compiled-path">{{ yamlPreview.sources.path }}</span>
          </summary>
          <pre>{{ yamlPreview.sources.content }}</pre>
        </details>
      </div>
    </div>

    <div class="card mt12">
      <div class="step-header step-header-between">
        <span>🧪 Test Lab — Replay / State Diff / Idempotency</span>
        <button
          type="button"
          class="btn btn-outline btn-sm"
          :disabled="testLabLoading || !conn.connected"
          :title="!conn.connected ? 'Kết nối database trên Dashboard để xem watermarks' : 'Tải lại pipeline_state'"
          @click="loadWatermarks"
        >
          {{ testLabLoading ? '⏳...' : '🔄 Reload Watermarks' }}
        </button>
      </div>

      <div class="testlab-main-grid">
        <div class="form-group">
          <label for="testlab-model">Models (select)</label>
          <input
            id="testlab-model"
            v-model="testLabModel"
            name="testlab_model"
            placeholder="vd: stg_raw_customers dim_customers"
          />
        </div>
        <div class="form-group">
          <label for="testlab-pipeline">Pipeline name (tùy chọn)</label>
          <input
            id="testlab-pipeline"
            v-model="testLabPipelineName"
            name="testlab_pipeline"
            placeholder="pipeline_name"
          />
        </div>
        <div class="form-group">
          <label for="testlab-context">Context</label>
          <select id="testlab-context" v-model="testLabContext" name="testlab_context">
            <option value="staging">staging</option>
            <option value="dimension">dimension</option>
            <option value="fact">fact</option>
          </select>
        </div>
      </div>

      <div class="testlab-range-grid mt8">
        <div class="form-group">
          <label for="replay-from-file">From log file</label>
          <input id="replay-from-file" v-model="replayFromFile" name="from_log_file" placeholder="vd: 1" />
        </div>
        <div class="form-group">
          <label for="replay-from-pos">From log pos</label>
          <input id="replay-from-pos" v-model="replayFromPos" name="from_log_pos" placeholder="vd: 100" />
        </div>
        <div class="form-group">
          <label for="replay-to-file">To log file</label>
          <input id="replay-to-file" v-model="replayToFile" name="to_log_file" placeholder="vd: 1" />
        </div>
        <div class="form-group">
          <label for="replay-to-pos">To log pos</label>
          <input id="replay-to-pos" v-model="replayToPos" name="to_log_pos" placeholder="vd: 500" />
        </div>
      </div>

      <div class="run-buttons mt12">
        <button type="button" class="btn btn-outline" :disabled="testLabLoading || !conn.connected" @click="captureBaseline">📌 Capture baseline</button>
        <button type="button" class="btn btn-outline" :disabled="testLabLoading || !conn.connected || !baselineRows.length" @click="runStateDiff">🔍 State diff</button>
        <button type="button" class="btn btn-primary" :disabled="testLabLoading || !conn.connected || !testLabModel.trim()" @click="runReplayRange">▶️ Replay range</button>
        <button type="button" class="btn btn-primary" :disabled="testLabLoading || !conn.connected || !testLabModel.trim()" @click="runIdempotencyCheck">♻️ Idempotency check</button>
      </div>

      <div v-if="testLabError" class="error-text mt8">⚠️ {{ testLabError }}</div>

      <div class="lineage-edge-list mt8" v-if="watermarkRows.length">
        <div class="lineage-edge-header">pipeline_state watermarks ({{ watermarkRows.length }})</div>
        <div class="lineage-edge-row" v-for="w in watermarkRows.slice(0, 30)" :key="`${w.pipeline_name}-${w.last_log_file}-${w.last_log_pos}`">
          <code>{{ w.pipeline_name }}</code>
          <span class="lineage-edge-type">({{ w.last_log_file }}, {{ w.last_log_pos }})</span>
        </div>
      </div>

      <div v-if="stateDiff" class="compiled-preview mt8">
        <div class="lineage-edge-header">
          State diff — changed: {{ stateDiff.counts?.changed ?? 0 }}, added: {{ stateDiff.counts?.added ?? 0 }}, removed: {{ stateDiff.counts?.removed ?? 0 }}
        </div>
        <pre>{{ JSON.stringify(stateDiff, null, 2) }}</pre>
      </div>

      <div v-if="replayResult" class="compiled-preview mt8">
        <div class="lineage-edge-header">Replay result</div>
        <pre>{{ JSON.stringify(replayResult, null, 2) }}</pre>
      </div>

      <div v-if="idempotencyResult" class="compiled-preview mt8">
        <div class="lineage-edge-header">
          Idempotency:
          <span :class="idempotencyResult.idempotent ? 'badge badge-success' : 'badge badge-error'">
            {{ idempotencyResult.idempotent ? 'PASS' : 'FAIL' }}
          </span>
        </div>
        <pre>{{ JSON.stringify(idempotencyResult, null, 2) }}</pre>
      </div>
    </div>

    <p v-if="pipeline.error" class="error-text">⚠️ {{ pipeline.error }}</p>
  </div>
</template>

<style scoped>
.pipeline-view { padding: 24px 0; max-width: 1120px; width: 100%; min-width: 0; }
.page-hdr { border-bottom: 4px solid var(--c-primary); padding-bottom: .8em; margin-bottom: 1.5em; }
.page-hdr h1 { font-size: 1.5em; margin-bottom: .1em; color: var(--c-text-bold); }
.page-hdr p  { color: var(--c-text-muted); font-size: .85em; margin: 0; }
.step-header { font-size: .72em; font-weight: 700; text-transform: uppercase; letter-spacing: .14em; color: var(--c-text-muted); margin-bottom: .9em; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.step-header-between { justify-content: space-between; }
.disconnected-hint {
  background: var(--c-bg-alt);
  border-left: 3px solid var(--c-primary);
  border-radius: 0 4px 4px 0;
  padding: 8px 12px;
  font-size: .82em;
  color: var(--c-text);
  margin-bottom: 12px;
}
.mt8  { margin-top: 8px; }
.mt12 { margin-top: 12px; }
.run-buttons { display: flex; gap: 8px; flex-wrap: wrap; }
.form-group { display: flex; flex-direction: column; margin-bottom: 0; min-width: 0; }
.form-group label { font-size: .76em; font-weight: 600; color: var(--c-text-bold); margin-bottom: .3em; text-transform: uppercase; letter-spacing: .05em; }
.form-group input, .form-group select { width: 100%; min-width: 0; padding: 7px 10px; border: 1px solid var(--c-border-solid); border-radius: 6px; background: var(--c-bg-input); color: var(--c-text-bold); font-size: .85em; }
.cmd-row { display: flex; gap: 8px; flex-wrap: wrap; }
.cmd-row input { min-width: 220px; }
.model-actions { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.model-actions input { min-width: 220px; }
.testlab-main-grid { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 1.3fr) minmax(130px, 0.9fr); gap: 10px; }
.testlab-range-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }
@media (max-width: 960px) {
  .testlab-main-grid { grid-template-columns: 1fr; }
  .testlab-range-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 560px) {
  .testlab-range-grid { grid-template-columns: 1fr; }
}
.checkbox-label { display: flex; align-items: center; gap: 6px; font-size: .85em; cursor: pointer; color: var(--c-text-bold); }
.output-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: .75em; flex-wrap: wrap; gap: 8px; }
.status-badges { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.run-summary { display: flex; align-items: center; gap: 12px; margin-top: 12px; flex-wrap: wrap; }
.error-text { color: var(--c-danger); margin-top: 10px; font-size: .85em; font-weight: 500; }
/* Lineage DAG */
.lineage-dag { display: flex; align-items: flex-start; gap: 6px; overflow-x: auto; padding: 12px 4px; }
.dag-col { display: flex; flex-direction: column; align-items: center; min-width: 120px; }
.dag-layer-label { font-size: .72em; font-weight: 700; text-transform: uppercase; letter-spacing: .1em; color: var(--c-text-muted); margin-bottom: 6px; }
.dag-layer-count { font-size: .7em; color: var(--c-text-muted); margin-top: 6px; }
.dag-items { display: flex; flex-direction: column; gap: 4px; min-height: 24px; align-items: center; }
.dag-empty { font-size: .75em; color: var(--c-text-muted); font-style: italic; }
.dag-chip { padding: 2px 10px; border-radius: 10px; font-size: .72em; font-weight: 600; max-width: 140px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dag-chip.staging { background: var(--c-badge-info-bg); color: var(--c-badge-info-text); }
.dag-chip.dim { background: var(--c-info-bg); color: var(--c-info); }
.dag-chip.fact { background: var(--c-chip-bg); color: var(--c-chip-text); }
.dag-arrow { font-size: 1.6em; color: var(--c-text-muted); align-self: center; padding: 0 4px; }
.lineage-loading, .lineage-empty { padding: 16px; text-align: center; color: var(--c-text-muted); font-size: .85em; }
.lineage-summary { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 8px; }
.lineage-edge-list { border: 1px solid var(--c-border); border-radius: 6px; background: var(--c-bg-alt); padding: 8px; max-height: 220px; overflow-y: auto; }
.lineage-edge-header { font-size: .72em; font-weight: 700; text-transform: uppercase; letter-spacing: .08em; color: var(--c-text-muted); margin-bottom: 6px; }
.lineage-edge-row { display: flex; align-items: center; gap: 6px; font-size: .78em; padding: 3px 0; border-bottom: 1px dashed var(--c-border); }
.lineage-edge-row:last-child { border-bottom: none; }
.dag-arrow-inline { color: var(--c-text-muted); }
.lineage-edge-type { margin-left: auto; font-size: .72em; color: var(--c-text-muted); text-transform: uppercase; }
.error-excerpt pre { margin: 0; background: #1a1d23; color: #f2b8b5; padding: 10px; border-radius: 6px; font-size: .76em; white-space: pre-wrap; max-height: 180px; overflow-y: auto; }
.failed-models { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.diagnostics-panel { border: 1px solid rgba(245,106,106,.35); background: rgba(245,106,106,.05); border-radius: 8px; padding: 10px; }
.diag-row { border-bottom: 1px dashed rgba(245,106,106,.25); padding: 8px 0; }
.diag-row:last-child { border-bottom: none; }
.diag-main { display: flex; align-items: baseline; gap: 8px; color: var(--c-text-bold); font-size: .83em; }
.diag-type { text-transform: uppercase; font-size: .68em; letter-spacing: .08em; color: var(--c-danger); font-weight: 700; }
.diag-meta { display: flex; align-items: center; gap: 8px; margin-top: 4px; color: var(--c-text-muted); font-size: .74em; }
.diag-row pre { margin: 6px 0 0; background: #13161c; color: #f8d5d2; padding: 8px; border-radius: 6px; font-size: .75em; white-space: pre-wrap; max-height: 140px; overflow-y: auto; }
.compiled-preview { border: 1px solid var(--c-border); background: var(--c-bg-alt); border-radius: 8px; padding: 10px; }
.compiled-item { border: 1px solid var(--c-border); border-radius: 6px; background: var(--c-bg); margin-bottom: 8px; }
.compiled-item:last-child { margin-bottom: 0; }
.compiled-item summary { cursor: pointer; list-style: none; display: flex; align-items: center; gap: 8px; padding: 8px; }
.compiled-path { color: var(--c-text-muted); font-size: .72em; margin-left: auto; }
.compiled-item pre { margin: 0; padding: 10px; background: #0d1117; color: #9be9a8; font-size: .76em; white-space: pre-wrap; max-height: 220px; overflow-y: auto; border-top: 1px solid var(--c-border); }
select {
  padding: 7px 10px;
  border: 1px solid var(--c-border-solid);
  border-radius: 6px;
  background: var(--c-bg-input);
  color: var(--c-text-bold);
  font-size: .85em;
}
</style>

