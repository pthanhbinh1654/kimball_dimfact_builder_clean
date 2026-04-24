<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { dbtCompile, dbtTest } from '@/api'
import { dbtPersistRun } from '@/utils/dbtPersistRun'
import type { DbtCommandResponse, DbtCompileResponse, DbtDiagnostic } from '@/types'

type TabKey = 'sql' | 'compiled' | 'yaml' | 'diagnostics'

const props = withDefaults(defineProps<{
  kind: 'staging' | 'dimension' | 'fact'
  modelName: string
  generatedSql: string
  sqlTitle?: string
}>(), {
  sqlTitle: 'Generated SQL',
})

const activeTab = ref<TabKey>('sql')
const autoCompile = ref(false)
const splitDiffView = ref(true)

const compileLoading = ref(false)
const testLoading = ref(false)
const runLoading = ref(false)

const compileError = ref('')
const testError = ref('')
const runError = ref('')
const statusMessage = ref('')

const compileResult = ref<DbtCompileResponse | null>(null)
const testResult = ref<DbtCommandResponse | null>(null)
const runResult = ref<Record<string, any> | null>(null)

const canExecute = computed(() => {
  return Boolean(props.modelName?.trim() && props.generatedSql?.trim())
})

const compiledArtifacts = computed(() => compileResult.value?.compiled_sql ?? [])
const hasCompiledSql = computed(() => compiledArtifacts.value.length > 0)
const hasYamlPreview = computed(() => Boolean(compileResult.value?.yaml_preview?.schema || compileResult.value?.yaml_preview?.sources))
const primaryCompiledSql = computed(() => compiledArtifacts.value[0]?.content ?? '')

const runLogs = computed(() => {
  return [runResult.value?.stdout, runResult.value?.stderr].filter(Boolean).join('\n').trim()
})

function normalizeDiagnostics(items?: DbtDiagnostic[] | null): DbtDiagnostic[] {
  return Array.isArray(items) ? items : []
}

const diagnostics = computed(() => {
  const merged = [
    ...normalizeDiagnostics(compileResult.value?.diagnostics),
    ...normalizeDiagnostics(testResult.value?.diagnostics),
  ]
  const seen = new Set<string>()
  return merged.filter((d) => {
    const key = `${d.error_type}|${d.file}|${d.line}|${d.column}|${d.message}`
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
})

let compileTimer: ReturnType<typeof setTimeout> | null = null

function clearCompileTimer() {
  if (compileTimer) {
    clearTimeout(compileTimer)
    compileTimer = null
  }
}

onBeforeUnmount(() => {
  clearCompileTimer()
})

watch(
  () => [props.generatedSql, props.modelName, autoCompile.value],
  () => {
    if (!autoCompile.value || !canExecute.value) return
    clearCompileTimer()
    compileTimer = setTimeout(() => {
      void doCompile(true)
    }, 700)
  },
)

watch(
  () => props.generatedSql,
  () => {
    if (activeTab.value !== 'sql') {
      statusMessage.value = 'SQL đã thay đổi. Hãy compile lại để cập nhật artifact.'
    }
  },
)

async function doCompile(isAuto = false) {
  if (!canExecute.value || compileLoading.value) return
  compileLoading.value = true
  compileError.value = ''
  statusMessage.value = isAuto ? 'Auto compile…' : ''

  try {
    const { data } = await dbtCompile({
      model: props.modelName.trim(),
      kind: props.kind,
      name: props.modelName.trim(),
      sql: props.generatedSql,
    })

    compileResult.value = data
    if (!data.success) {
      compileError.value = data.error ?? data.error_excerpt ?? 'dbt compile failed'
      activeTab.value = 'diagnostics'
    } else {
      statusMessage.value = isAuto ? 'Auto compile thành công.' : 'Compile thành công.'
      activeTab.value = data.compiled_sql?.length ? 'compiled' : 'diagnostics'
    }
  } catch (e: any) {
    compileError.value = e?.response?.data?.error ?? e?.message ?? 'dbt compile failed'
    activeTab.value = 'diagnostics'
  } finally {
    compileLoading.value = false
  }
}

async function doTestModelOnly() {
  if (!props.modelName?.trim() || testLoading.value) return
  testLoading.value = true
  testError.value = ''
  try {
    const { data } = await dbtTest({ model: props.modelName.trim() })
    testResult.value = data
    if (!data.success) {
      testError.value = data.error ?? data.error_excerpt ?? 'dbt test failed'
    } else {
      statusMessage.value = 'Test model thành công.'
    }
    activeTab.value = 'diagnostics'
  } catch (e: any) {
    testError.value = e?.response?.data?.error ?? e?.message ?? 'dbt test failed'
    activeTab.value = 'diagnostics'
  } finally {
    testLoading.value = false
  }
}

async function doRun() {
  if (!canExecute.value || runLoading.value) return
  runLoading.value = true
  runError.value = ''

  try {
    const data = await dbtPersistRun({
      kind: props.kind,
      name: props.modelName.trim(),
      sql: props.generatedSql,
    })
    runResult.value = data
    if (!data?.success) {
      runError.value = data?.error != null ? String(data.error) : 'dbt run thất bại.'
      activeTab.value = 'diagnostics'
    } else {
      statusMessage.value = 'Run model thành công.'
      activeTab.value = 'diagnostics'
    }
  } catch (e: any) {
    runError.value = e?.response?.data?.error ?? e?.message ?? 'dbt run failed'
    activeTab.value = 'diagnostics'
  } finally {
    runLoading.value = false
  }
}
</script>

<template>
  <div class="builder-debug card">
    <div class="builder-debug-head">
      <div>
        <div class="builder-debug-title">🛠 Builder Debug Panel</div>
        <div class="builder-debug-sub">Flow: Generate → Compile → Fix → Run → Test model</div>
        <div class="builder-debug-note">
          <strong>Run</strong> ghi SQL vào <code>models/</code> (staging / dimensions / facts) rồi <code>dbt run --select</code> cho đúng model.
          Nếu trùng file, modal hiển thị rõ <strong>file hiện có</strong>, <strong>tên model đang lưu</strong> và <strong>đường dẫn khi lưu tên khác</strong>; chọn ghi đè hoặc lưu file mới. Không chạy toàn bộ DAG/seed/snapshot.
        </div>
      </div>
      <div class="builder-debug-actions">
        <button class="btn btn-outline btn-sm" :disabled="!canExecute || compileLoading" @click="doCompile()">
          {{ compileLoading ? '⏳ Compile…' : 'Compile' }}
        </button>
        <button class="btn btn-outline btn-sm" :disabled="!modelName?.trim() || testLoading" @click="doTestModelOnly">
          {{ testLoading ? '⏳ Test…' : 'Test model only' }}
        </button>
        <button class="btn btn-primary btn-sm" :disabled="!canExecute || runLoading" @click="doRun">
          {{ runLoading ? '⏳ Run…' : 'Run' }}
        </button>
      </div>
    </div>

    <div class="builder-debug-tools mt8">
      <label class="checkbox-label">
        <input v-model="autoCompile" type="checkbox" />
        Auto compile khi SQL thay đổi
      </label>
      <label class="checkbox-label" v-if="hasCompiledSql">
        <input v-model="splitDiffView" type="checkbox" />
        So sánh Generated vs Compiled SQL
      </label>
      <span v-if="statusMessage" class="status-msg">{{ statusMessage }}</span>
    </div>

    <div class="builder-tabs mt8">
      <button class="builder-tab" :class="{ active: activeTab === 'sql' }" @click="activeTab = 'sql'">SQL Preview</button>
      <button class="builder-tab" :class="{ active: activeTab === 'compiled' }" @click="activeTab = 'compiled'">Compiled SQL</button>
      <button class="builder-tab" :class="{ active: activeTab === 'yaml' }" @click="activeTab = 'yaml'">YAML Preview</button>
      <button class="builder-tab" :class="{ active: activeTab === 'diagnostics' }" @click="activeTab = 'diagnostics'">Diagnostics</button>
    </div>

    <div v-if="activeTab === 'sql'" class="builder-tab-content">
      <div class="block-title">{{ sqlTitle }}</div>
      <pre class="code-block">{{ generatedSql || '-- Chưa có SQL preview --' }}</pre>
    </div>

    <div v-else-if="activeTab === 'compiled'" class="builder-tab-content">
      <div v-if="compileLoading" class="empty-hint">Đang compile…</div>
      <div v-else-if="!hasCompiledSql" class="empty-hint">Chưa có compiled SQL. Nhấn Compile để tạo artifact.</div>
      <template v-else>
        <div v-if="splitDiffView" class="sql-diff-grid">
          <div>
            <div class="block-title">Generated SQL</div>
            <pre class="code-block">{{ generatedSql }}</pre>
          </div>
          <div>
            <div class="block-title">Compiled SQL</div>
            <pre class="code-block">{{ primaryCompiledSql }}</pre>
          </div>
        </div>

        <details v-for="artifact in compiledArtifacts" :key="artifact.path" class="compiled-item mt8">
          <summary>
            <code>{{ artifact.name }}</code>
            <span class="compiled-path">{{ artifact.path }}</span>
          </summary>
          <pre class="code-block">{{ artifact.content }}</pre>
        </details>
      </template>
    </div>

    <div v-else-if="activeTab === 'yaml'" class="builder-tab-content">
      <div v-if="!hasYamlPreview" class="empty-hint">Chưa có YAML preview. Nhấn Compile để xem schema/sources.</div>
      <template v-else>
        <details v-if="compileResult?.yaml_preview?.schema" class="compiled-item" open>
          <summary>
            <code>schema.yml</code>
            <span class="compiled-path">{{ compileResult.yaml_preview.schema.path }}</span>
          </summary>
          <pre class="code-block">{{ compileResult.yaml_preview.schema.content }}</pre>
        </details>
        <details v-if="compileResult?.yaml_preview?.sources" class="compiled-item mt8" open>
          <summary>
            <code>sources.yml</code>
            <span class="compiled-path">{{ compileResult.yaml_preview.sources.path }}</span>
          </summary>
          <pre class="code-block">{{ compileResult.yaml_preview.sources.content }}</pre>
        </details>
      </template>
    </div>

    <div v-else class="builder-tab-content">
      <div v-if="compileError || testError || runError" class="diag-errors">
        <div v-if="compileError" class="diag-error">⚠️ Compile: {{ compileError }}</div>
        <div v-if="testError" class="diag-error">⚠️ Test: {{ testError }}</div>
        <div v-if="runError" class="diag-error">⚠️ Run: {{ runError }}</div>
      </div>

      <div v-if="testResult" class="diag-summary mt8">
        <span class="badge badge-success">PASS: {{ testResult.models_passed ?? 0 }}</span>
        <span class="badge badge-error">FAIL: {{ testResult.models_failed ?? 0 }}</span>
      </div>

      <div v-if="diagnostics.length" class="diag-list mt8">
        <div class="diag-row" v-for="(d, idx) in diagnostics" :key="`${idx}-${d.message}`">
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
          <pre v-if="d.snippet" class="diag-snippet">{{ d.snippet }}</pre>
        </div>
      </div>
      <div v-else class="empty-hint mt8">Chưa có diagnostics. Hãy chạy Compile/Test để phân tích.</div>

      <details v-if="runLogs" class="compiled-item mt8">
        <summary><code>Run logs</code></summary>
        <pre class="code-block">{{ runLogs }}</pre>
      </details>

      <details v-if="testResult?.stdout || testResult?.stderr" class="compiled-item mt8">
        <summary><code>Test logs</code></summary>
        <pre class="code-block">{{ [testResult?.stdout, testResult?.stderr].filter(Boolean).join('\n') }}</pre>
      </details>
    </div>
  </div>
</template>

<style scoped>
.builder-debug-head { display: flex; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.builder-debug-title { font-size: .82em; font-weight: 700; text-transform: uppercase; letter-spacing: .08em; color: var(--c-text-muted); }
.builder-debug-sub { font-size: .78em; color: var(--c-text-muted); margin-top: 2px; }
.builder-debug-note { margin-top: 6px; font-size: .74em; color: var(--c-text-muted); max-width: 760px; line-height: 1.35; }
.builder-debug-actions { display: flex; gap: 8px; flex-wrap: wrap; }
.builder-debug-tools { display: flex; gap: 12px; flex-wrap: wrap; align-items: center; }
.status-msg { font-size: .76em; color: var(--c-text-muted); font-style: italic; }

.builder-tabs { display: flex; gap: 6px; flex-wrap: wrap; }
.builder-tab {
  padding: 5px 10px;
  border: 1px solid var(--c-border);
  background: var(--c-bg-alt);
  color: var(--c-text);
  border-radius: 6px;
  cursor: pointer;
  font-size: .78em;
}
.builder-tab.active { background: var(--c-primary); color: #fff; border-color: var(--c-primary); }

.builder-tab-content { margin-top: 8px; }
.block-title { font-size: .72em; text-transform: uppercase; letter-spacing: .08em; color: var(--c-text-muted); margin-bottom: 6px; font-weight: 700; }

.code-block {
  margin: 0;
  background: #0d1117;
  color: #d4d4d4;
  border-radius: 6px;
  padding: 10px;
  font-size: .76em;
  line-height: 1.45;
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 320px;
  overflow: auto;
}

.sql-diff-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.compiled-item {
  border: 1px solid var(--c-border);
  border-radius: 6px;
  overflow: hidden;
  background: var(--c-bg);
}
.compiled-item summary { cursor: pointer; padding: 8px 10px; display: flex; align-items: center; gap: 8px; }
.compiled-path { margin-left: auto; color: var(--c-text-muted); font-size: .72em; }

.diag-errors { display: grid; gap: 6px; }
.diag-error { color: var(--c-danger); font-size: .82em; }
.diag-summary { display: flex; gap: 8px; }

.diag-list { border: 1px solid rgba(245,106,106,.25); border-radius: 6px; padding: 8px; background: rgba(245,106,106,.03); }
.diag-row { padding: 6px 0; border-bottom: 1px dashed rgba(245,106,106,.22); }
.diag-row:last-child { border-bottom: none; }
.diag-main { display: flex; gap: 8px; align-items: baseline; font-size: .82em; }
.diag-type { text-transform: uppercase; font-size: .68em; letter-spacing: .08em; color: var(--c-danger); font-weight: 700; }
.diag-meta { display: flex; gap: 8px; margin-top: 3px; color: var(--c-text-muted); font-size: .74em; }
.diag-snippet {
  margin: 6px 0 0;
  background: #13161c;
  color: #f8d5d2;
  border-radius: 6px;
  padding: 8px;
  font-size: .74em;
  max-height: 180px;
  overflow: auto;
  white-space: pre-wrap;
}

.empty-hint { font-size: .8em; color: var(--c-text-muted); }

@media (max-width: 980px) {
  .sql-diff-grid { grid-template-columns: 1fr; }
}
</style>
