<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { dbtRun, dbtRunSql, fetchDbtExistingFiles, fetchSchemas } from '@/api'
import { useConnectionStore } from '@/stores/connection'

type Mode = 'existing' | 'paste'
type RunStatus = 'idle' | 'running' | 'success' | 'error'
/** Chế độ tên bảng khi paste trùng model trong project (sql_runner) */
type PasteRelationMode = 'safe' | 'overwrite' | 'append'
type Topic = 'staging' | 'dimension' | 'fact'

interface ExistingFileItem {
  filename: string
  path: string
  model_name: string
  topic: Topic
}

interface ExistingFileRunResult {
  status: RunStatus
  exitCode: number | null
  stdout: string
  stderr: string
  error: string | null
}

const conn = useConnectionStore()
const mode = ref<Mode>('existing')

const schemas = ref<string[]>([])
const schemasLoading = ref(false)
const schemasError = ref<string | null>(null)
const inputSchema = ref<string>('')
const outputSchema = ref<string>('')
const schemaRequiredMsg = 'Bắt buộc chọn cả schema nguồn và schema đích trước khi chạy.'

const activeTopic = ref<Topic>('staging')
const topicOptions: Array<{ id: Topic; label: string }> = [
  { id: 'staging', label: 'Staging' },
  { id: 'dimension', label: 'Dimension' },
  { id: 'fact', label: 'Fact' },
]
const existingFiles = ref<Record<Topic, ExistingFileItem[]>>({
  staging: [],
  dimension: [],
  fact: [],
})
const existingLoading = ref(false)
const existingError = ref<string | null>(null)
const runningAll = ref(false)
const fileRunResult = ref<Record<string, ExistingFileRunResult>>({})

const sqlText = ref<string>('')
const targetName = ref<string>('')
/** Mặc định an toàn; overwrite = ghi đúng tên model; append = bảng phụ cố định __adhoc_paste */
const pasteRelationMode = ref<PasteRelationMode>('safe')
const pasteLoading = ref(false)
const pasteStatus = ref<RunStatus>('idle')
const pasteExitCode = ref<number | null>(null)
const pasteStdout = ref<string>('')
const pasteStderr = ref<string>('')
const pasteError = ref<string | null>(null)

const filesInTopic = computed(() => existingFiles.value[activeTopic.value] || [])
const hasRequiredSchemas = computed(() =>
  Boolean(inputSchema.value.trim()) && Boolean(outputSchema.value.trim()),
)

const runnerExampleSql = `select *
from {{ dimfact_input_table('cfla_phong_2') }}
limit 50`

function initRunResult(path: string): ExistingFileRunResult {
  if (!fileRunResult.value[path]) {
    fileRunResult.value[path] = {
      status: 'idle',
      exitCode: null,
      stdout: '',
      stderr: '',
      error: null,
    }
  }
  return fileRunResult.value[path]
}

function filterSchemas(list: string[]): string[] {
  return list.filter((name) => {
    const n = (name || '').toLowerCase()
    if (!n) return false
    if (n === 'information_schema' || n === 'pg_catalog') return false
    if (n.startsWith('pg_')) return false
    return true
  })
}

async function loadSchemas() {
  if (!conn.connected) {
    schemasError.value = 'Chưa kết nối Database. Vào Dashboard để kết nối trước.'
    return
  }
  schemasLoading.value = true
  schemasError.value = null
  try {
    const res = await fetchSchemas()
    schemas.value = filterSchemas((res.data?.schemas ?? []) as string[])
  } catch (err: any) {
    schemasError.value = err?.response?.data?.error || err?.message || 'Không tải được danh sách schema.'
  } finally {
    schemasLoading.value = false
  }
}

async function loadExistingFiles() {
  if (!conn.connected) {
    existingError.value = 'Chưa kết nối Database.'
    return
  }
  existingLoading.value = true
  existingError.value = null
  try {
    const { data } = await fetchDbtExistingFiles()
    existingFiles.value = {
      staging: data.staging || [],
      dimension: data.dimension || [],
      fact: data.fact || [],
    }
    for (const topic of topicOptions) {
      for (const f of existingFiles.value[topic.id]) initRunResult(f.path)
    }
  } catch (err: any) {
    existingError.value = err?.response?.data?.error || err?.message || 'Không tải được danh sách file.'
  } finally {
    existingLoading.value = false
  }
}

async function runOneExisting(file: ExistingFileItem) {
  if (!hasRequiredSchemas.value) {
    const r = initRunResult(file.path)
    r.status = 'error'
    r.error = schemaRequiredMsg
    r.stderr = schemaRequiredMsg
    return
  }
  const r = initRunResult(file.path)
  r.status = 'running'
  r.exitCode = null
  r.stdout = ''
  r.stderr = ''
  r.error = null
  try {
    const payload: Record<string, unknown> = { model: file.model_name }
    if (inputSchema.value.trim()) {
      payload.input_schema = inputSchema.value.trim()
      payload.source_schema = inputSchema.value.trim()
    }
    if (outputSchema.value.trim()) {
      payload.output_schema = outputSchema.value.trim()
      payload.schema = outputSchema.value.trim()
    }
    const { data } = await dbtRun(payload)
    r.status = data.success === true ? 'success' : 'error'
    r.exitCode = typeof data.exit_code === 'number' ? data.exit_code : null
    r.stdout = String(data.stdout || '')
    const errMsg = data.success === true ? '' : String(data.error || 'dbt run thất bại')
    r.stderr = String(data.stderr || (errMsg ? errMsg : ''))
    r.error = data.success === true ? null : errMsg
  } catch (err: any) {
    r.status = 'error'
    r.error = err?.response?.data?.error || err?.message || 'Lỗi gọi API'
  }
}

async function runAllExisting() {
  if (!hasRequiredSchemas.value) {
    existingError.value = schemaRequiredMsg
    return
  }
  runningAll.value = true
  try {
    for (const f of filesInTopic.value) {
      // tuần tự theo yêu cầu
      await runOneExisting(f)
    }
  } finally {
    runningAll.value = false
  }
}

function handleSqlFileChange(e: Event) {
  const target = e.target as HTMLInputElement | null
  const file = target?.files && target.files[0]
  if (!file) return
  const reader = new FileReader()
  reader.onload = () => {
    sqlText.value = typeof reader.result === 'string' ? reader.result : ''
  }
  reader.readAsText(file)
}

async function runPasteSql() {
  if (!hasRequiredSchemas.value) {
    pasteError.value = schemaRequiredMsg
    pasteStatus.value = 'error'
    return
  }
  const trimmed = sqlText.value.trim()
  if (!trimmed) {
    pasteError.value = 'Vui lòng nhập hoặc chọn file chứa SQL/dbt trước khi chạy.'
    pasteStatus.value = 'error'
    return
  }
  pasteLoading.value = true
  pasteStatus.value = 'running'
  pasteExitCode.value = null
  pasteStdout.value = ''
  pasteStderr.value = ''
  pasteError.value = null
  try {
    const payload: Record<string, unknown> = { sql_text: trimmed }
    if (inputSchema.value.trim()) payload.input_schema = inputSchema.value.trim()
    if (outputSchema.value.trim()) payload.output_schema = outputSchema.value.trim()
    if (targetName.value.trim()) payload.target_name = targetName.value.trim()
    if (pasteRelationMode.value !== 'safe') payload.relation_mode = pasteRelationMode.value
    const { data } = await dbtRunSql(payload as any)
    pasteStdout.value = data.stdout ?? ''
    pasteStderr.value = data.stderr ?? ''
    pasteExitCode.value = typeof data.exit_code === 'number' ? data.exit_code : null
    pasteStatus.value = data.success ? 'success' : 'error'
    if (!data.success && data.error) pasteError.value = data.error
  } catch (err: any) {
    pasteStatus.value = 'error'
    pasteError.value = err?.response?.data?.error || err?.message || 'Lỗi không xác định khi gọi API.'
  } finally {
    pasteLoading.value = false
  }
}

function copyToClipboard(text: string) {
  if (!text) return
  navigator.clipboard?.writeText(text).catch(() => {})
}

function hasVisibleRun(path: string): boolean {
  const r = initRunResult(path)
  return r.status !== 'idle'
}

onMounted(async () => {
  await conn.checkStatus()
  await loadSchemas()
  await loadExistingFiles()
})
</script>

<template>
  <section class="page">
    <header class="page-header">
      <div>
        <h1>dbt Runner</h1>
        <p class="subtitle">Chọn cách thực thi: chạy file có sẵn hoặc dán SQL/dbt.</p>
      </div>
    </header>

    <div class="card mode-switch">
      <button type="button" class="btn mode-btn" :class="mode === 'existing' ? 'btn-primary' : 'btn-outline'" @click="mode = 'existing'">
        1) Thực thi code có sẵn
      </button>
      <button type="button" class="btn mode-btn" :class="mode === 'paste' ? 'btn-primary' : 'btn-outline'" @click="mode = 'paste'">
        2) Thực thi code qua paste nội dung
      </button>
    </div>

    <section class="card config">
      <h2>Cấu hình dbt</h2>
      <p v-if="schemasError" class="warn">{{ schemasError }}</p>
      <p v-if="!hasRequiredSchemas" class="warn">{{ schemaRequiredMsg }}</p>
      <label class="config-line">
        <span>Schema nguồn (input_schema)</span>
        <select v-model="inputSchema" :disabled="schemasLoading || !schemas.length">
          <option value="">(Dùng mặc định từ cấu hình)</option>
          <option v-for="s in schemas" :key="s" :value="s">{{ s }}</option>
        </select>
      </label>
      <label class="config-line">
        <span>Schema đích (output_schema)</span>
        <select v-model="outputSchema" :disabled="schemasLoading || !schemas.length">
          <option value="">(Dùng mặc định từ cấu hình)</option>
          <option v-for="s in schemas" :key="s" :value="s">{{ s }}</option>
        </select>
      </label>
      <label v-if="mode === 'paste'" class="config-line">
        <span>Tên bảng/model đích (tùy chọn)</span>
        <input
          v-model="targetName"
          type="text"
          placeholder="Để trống = tự suy; hoặc tên model (stg_*/dim_*/fact_*), không phải tên bảng raw"
        />
      </label>
      <label v-if="mode === 'paste'" class="config-line paste-relation-mode">
        <span>Khi trùng tên model trong project</span>
        <select v-model="pasteRelationMode" class="paste-relation-select">
          <option value="safe">An toàn — tạo bảng …__adhoc_&lt;ngẫu nhiên&gt;</option>
          <option value="overwrite">Ghi đè — cùng tên bảng với model (có thể lỗi duplicate)</option>
          <option value="append">Ghi tiếp ổn định — …__adhoc_paste (mỗi lần chạy ghi đè nội dung bảng phụ)</option>
        </select>
      </label>
    </section>

    <section v-if="mode === 'existing'" class="card">
      <div class="topic-row">
        <label>
          Chủ đề file
          <select v-model="activeTopic">
            <option v-for="t in topicOptions" :key="t.id" :value="t.id">{{ t.label }}</option>
          </select>
        </label>
        <button class="btn btn-outline btn-sm" :disabled="existingLoading || !conn.connected" @click="loadExistingFiles">
          {{ existingLoading ? 'Đang tải…' : 'Làm mới danh sách' }}
        </button>
        <button class="btn btn-primary btn-sm" :disabled="runningAll || !filesInTopic.length || !hasRequiredSchemas" @click="runAllExisting">
          {{ runningAll ? 'Đang chạy tuần tự…' : 'Thực thi tất cả (tuần tự)' }}
        </button>
      </div>
      <p v-if="existingError" class="warn">{{ existingError }}</p>

      <table class="files-table">
        <thead>
          <tr>
            <th>File</th>
            <th>Model name (từ -- dimfact_model)</th>
            <th>Trạng thái</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <template v-for="f in filesInTopic" :key="f.path">
            <tr>
              <td><code>{{ f.path }}</code></td>
              <td><code>{{ f.model_name }}</code></td>
              <td>
                <span class="status-pill" :class="initRunResult(f.path).status">
                  {{ initRunResult(f.path).status }}
                </span>
              </td>
              <td class="text-right">
                <button class="btn btn-outline btn-sm" :disabled="initRunResult(f.path).status === 'running' || runningAll || !hasRequiredSchemas" @click="runOneExisting(f)">
                  {{ initRunResult(f.path).status === 'running' ? 'Đang chạy…' : 'Thực thi' }}
                </button>
              </td>
            </tr>
            <tr v-if="hasVisibleRun(f.path)" class="inline-log-row">
              <td colspan="4">
                <div class="inline-log-wrap">
                  <p v-if="initRunResult(f.path).error" class="warn">{{ initRunResult(f.path).error }}</p>
                  <div class="logs">
                    <div>
                      <div class="log-head"><strong>Stdout</strong><button class="btn btn-outline btn-sm" @click="copyToClipboard(initRunResult(f.path).stdout)">Copy</button></div>
                      <pre class="log-viewer">{{ initRunResult(f.path).stdout || 'Không có output.' }}</pre>
                    </div>
                    <div>
                      <div class="log-head"><strong>Stderr</strong><button class="btn btn-outline btn-sm" @click="copyToClipboard(initRunResult(f.path).stderr)">Copy</button></div>
                      <pre class="log-viewer error">{{ initRunResult(f.path).stderr || 'Không có lỗi.' }}</pre>
                    </div>
                  </div>
                </div>
              </td>
            </tr>
          </template>
          <tr v-if="!filesInTopic.length">
            <td colspan="4" class="muted">Không có file trong chủ đề này.</td>
          </tr>
        </tbody>
      </table>
    </section>

    <section v-else class="card">
      <div class="sql-input-header">
        <h2>SQL / dbt code</h2>
        <div class="actions">
          <label class="file-btn">
            Chọn file .sql
            <input type="file" accept=".sql,.txt" @change="handleSqlFileChange" />
          </label>
          <button class="btn btn-primary btn-sm" :disabled="pasteLoading || !hasRequiredSchemas" @click="runPasteSql">
            {{ pasteLoading ? 'Đang chạy...' : 'Chạy dbt SQL' }}
          </button>
        </div>
      </div>
      <textarea
        v-model="sqlText"
        class="sql-textarea"
        rows="18"
        spellcheck="false"
        placeholder="Dán SQL/dbt code vào đây hoặc chọn file .sql..."
      />
      <div class="hint-block">
        <p class="hint muted">
          <strong>Trùng tên model:</strong> mặc định dbt tránh trùng relation bằng hậu tố ngẫu nhiên.
          Chọn <em>Ghi đè</em> để materialize đúng tên bảng đã có; chọn <em>Ghi tiếp ổn định</em> để luôn ghi vào cùng bảng phụ
          <code>…__adhoc_paste</code> (table = thay toàn bộ dòng; muốn nối dòng hãy viết <code>UNION</code>/<code>INSERT</code> trong SQL).
        </p>
        <p class="hint"><strong>source():</strong> dùng source name trong <code>sources.yml</code>, không phải tên schema DB.</p>
        <p class="hint"><strong>Macro tiện ích:</strong> dùng <code>dimfact_input_table('ten_bang')</code> khi cần đọc bảng nguồn.</p>
        <p class="hint muted">Ví dụ:</p>
        <pre class="sql-snippet">{{ runnerExampleSql }}</pre>
      </div>

      <div class="result-head">
        <span class="status-pill" :class="pasteStatus">{{ pasteStatus }}</span>
        <span v-if="pasteExitCode !== null" class="muted">exit_code: {{ pasteExitCode }}</span>
      </div>
      <p v-if="pasteError" class="warn">{{ pasteError }}</p>
      <div class="logs">
        <div>
          <div class="log-head"><strong>Stdout</strong><button class="btn btn-outline btn-sm" @click="copyToClipboard(pasteStdout)">Copy</button></div>
          <pre class="log-viewer">{{ pasteStdout || 'Không có output.' }}</pre>
        </div>
        <div>
          <div class="log-head"><strong>Stderr</strong><button class="btn btn-outline btn-sm" @click="copyToClipboard(pasteStderr)">Copy</button></div>
          <pre class="log-viewer error">{{ pasteStderr || 'Không có lỗi.' }}</pre>
        </div>
      </div>
    </section>
  </section>
</template>

<style scoped>
.page { display: flex; flex-direction: column; gap: 1rem; }
.page-header h1 { margin: 0; font-size: 1.4rem; }
.subtitle { margin: .25rem 0 0; color: var(--c-text-muted); font-size: .9rem; }
.card { background: var(--c-bg-card); border: 1px solid var(--c-border); border-radius: 8px; padding: 1rem 1.1rem; }
.mode-switch { display: flex; gap: .5rem; flex-wrap: wrap; }
.mode-btn { padding: .45rem .7rem; }
.config h2 { margin: 0 0 .7rem; font-size: 1rem; }
.config-line { display: grid; grid-template-columns: 290px minmax(220px, 1fr); gap: .7rem; align-items: center; margin: .45rem 0; font-size: .86rem; }
.config-line input, .config-line select { padding: .35rem .5rem; border: 1px solid var(--c-border); border-radius: 4px; }
.topic-row { display: flex; gap: .6rem; align-items: end; flex-wrap: wrap; margin-bottom: .7rem; }
.topic-row label { display: flex; flex-direction: column; gap: .2rem; font-size: .85rem; }
.topic-row select { padding: .35rem .45rem; border: 1px solid var(--c-border); border-radius: 4px; }
.files-table { width: 100%; border-collapse: collapse; font-size: .84rem; }
.files-table th, .files-table td { border-bottom: 1px solid var(--c-border); padding: .5rem .4rem; text-align: left; vertical-align: top; }
.text-right { text-align: right; }
.status-pill { display: inline-block; padding: .15rem .55rem; border-radius: 999px; font-size: .74rem; font-weight: 700; text-transform: uppercase; border: 1px solid transparent; }
.status-pill.idle { background: var(--c-badge-off-bg); color: var(--c-badge-off-text); }
.status-pill.running { background: var(--c-badge-warning-bg); color: var(--c-badge-warning-text); border-color: var(--c-warning); }
.status-pill.success { background: rgba(46,204,113,.16); color: var(--c-success); border-color: rgba(46,204,113,.45); }
.status-pill.error { background: rgba(231,76,60,.16); color: var(--c-danger); border-color: rgba(231,76,60,.45); }
.inline-log-row td { background: var(--c-bg-alt); }
.inline-log-wrap { padding: .35rem 0 .5rem; }
.sql-input-header { display: flex; justify-content: space-between; gap: .7rem; align-items: center; margin-bottom: .5rem; }
.actions { display: flex; gap: .5rem; }
.file-btn { position: relative; overflow: hidden; border: 1px dashed var(--c-border-solid); background: var(--c-bg-alt); color: var(--c-text-bold); padding: .35rem .6rem; border-radius: 4px; font-size: .8rem; cursor: pointer; }
.file-btn input[type='file'] { position: absolute; inset: 0; opacity: 0; cursor: pointer; }
.sql-textarea { width: 100%; min-height: 260px; border: 1px solid var(--c-border-solid); border-radius: 4px; padding: .6rem; background: var(--c-bg-input); color: var(--c-text-bold); font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: .8rem; }
.hint-block { margin-top: .5rem; }
.hint { margin: .2rem 0; font-size: .78rem; color: var(--c-text-muted); }
.hint.muted { opacity: .9; }
.sql-snippet { margin: .2rem 0 0; padding: .45rem .55rem; background: var(--c-bg-code); color: var(--c-text-bold); border: 1px solid var(--c-border); border-radius: 4px; font-size: .75rem; white-space: pre-wrap; }
.result-head { display: flex; gap: .6rem; align-items: center; margin-top: .75rem; flex-wrap: wrap; }
.muted { color: var(--c-text-muted); font-size: .8rem; }
.warn { color: var(--c-danger); font-size: .8rem; margin: .25rem 0; font-weight: 500; }
.logs { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: .7rem; margin-top: .5rem; }
.log-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: .25rem; font-size: .82rem; }
.log-viewer { background: #111; color: #f0f0f0; border-radius: 4px; padding: .55rem .6rem; font-size: .76rem; max-height: 260px; overflow: auto; white-space: pre-wrap; }
.log-viewer.error { background: #1b1414; }
@media (max-width: 980px) {
  .config-line { grid-template-columns: 1fr; }
  .logs { grid-template-columns: 1fr; }
}
</style>

