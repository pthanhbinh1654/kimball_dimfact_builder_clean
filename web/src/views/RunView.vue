<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { extractApiError, runsApi, type RunRecord } from '@/api/v2'
import { useStudioStore } from '@/stores/studio'

const router = useRouter()
const studio = useStudioStore()

const activeRun = ref<RunRecord | null>(null)
const starting = ref(false)
const errorMsg = ref('')
const selectedModels = ref<string[]>([])

const previewLoading = ref(false)
const previewData = ref<{
  schema: string
  table: string
  columns: string[]
  rows: unknown[][]
  row_count: number | null
} | null>(null)

let pollTimer: number | null = null

const isRunning = computed(() => activeRun.value?.status === 'running')
const passedModels = computed(() => (activeRun.value?.models || []).filter((m) => m.status === 'pass').length)
const passedTests = computed(() => (activeRun.value?.tests || []).filter((t) => t.status === 'pass').length)
const progressPct = computed(() => {
  if (!activeRun.value) return 0
  if (activeRun.value.status === 'success') return 100
  return activeRun.value.progress?.percent ?? 0
})
const currentStepText = computed(() => activeRun.value?.progress?.current_item || 'Đang thực thi...')
const lastLogLine = computed(() => {
  const logs = activeRun.value?.logs || []
  for (let i = logs.length - 1; i >= 0; i -= 1) {
    const ln = (logs[i] || '').trim()
    if (ln && !/^\d{2}:\d{2}:\d{2}$/.test(ln)) return ln
  }
  return ''
})

function stopPolling() {
  if (pollTimer !== null) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
}

function startPolling(runId: string) {
  stopPolling()
  pollTimer = window.setInterval(async () => {
    try {
      const { data } = await runsApi.get(runId)
      activeRun.value = data.run
      if (data.run.status !== 'running') {
        stopPolling()
      }
    } catch {
      stopPolling()
    }
  }, 350)
}

async function handleRunBuild(runAll = true) {
  errorMsg.value = ''
  previewData.value = null
  starting.value = true
  try {
    const select = runAll ? [] : selectedModels.value
    const { data } = await runsApi.start(select)
    activeRun.value = data.run
    startPolling(data.run.run_id)
  } catch (err) {
    errorMsg.value = extractApiError(err)
  } finally {
    starting.value = false
  }
}

async function handlePreview(schema: string, table: string) {
  errorMsg.value = ''
  previewLoading.value = true
  try {
    const { data } = await runsApi.previewOutput(schema, table, 20)
    previewData.value = data
  } catch (err) {
    errorMsg.value = extractApiError(err)
  } finally {
    previewLoading.value = false
  }
}

onMounted(async () => {
  await studio.refreshModels().catch((err) => {
    console.debug('RunView initial model refresh skipped:', err)
  })
  try {
    const { data } = await runsApi.latest()
    if (data.run) {
      activeRun.value = data.run
      if (data.run.status === 'running') {
        startPolling(data.run.run_id)
      }
    }
  } catch (err) {
    console.debug('No previous run loaded:', err)
  }
})

onBeforeUnmount(stopPolling)
</script>

<template>
  <section class="run-page">
    <div class="page-head">
      <div>
        <h1>3. Chạy &amp; Kiểm tra dữ liệu</h1>
        <p class="muted">
          Theo dõi trực tiếp tiến độ từng bảng từ <strong>Staging → Dimension → Fact</strong> theo thời gian thực và xem kết quả ngay sau khi hoàn tất.
        </p>
      </div>
      <div class="row-actions">
        <button
          type="button"
          class="btn btn-primary"
          :disabled="!studio.connected || studio.models.length === 0 || isRunning || starting"
          @click="handleRunBuild(true)"
        >
          {{ isRunning ? '⟳ Đang chạy...' : '▶ Chạy toàn bộ (dbt build)' }}
        </button>
        <button type="button" class="btn" @click="router.push('/lineage')">
          Xem Sơ đồ luồng →
        </button>
      </div>
    </div>

    <div v-if="!studio.connected" class="alert alert-info">
      Chưa kết nối cơ sở dữ liệu. Vào <RouterLink to="/sources">Bước 1: Nguồn dữ liệu</RouterLink> để kết nối trước.
    </div>
    <div v-else-if="studio.models.length === 0" class="alert alert-info">
      Chưa có mô hình nào để chạy. Hãy tạo Staging / Dimension / Fact ở <RouterLink to="/models">Bước 2: Mô hình</RouterLink>.
    </div>
    <div v-if="errorMsg" class="alert alert-error" role="alert">{{ errorMsg }}</div>

    <!-- Optional partial run selector -->
    <details v-if="studio.models.length > 0" class="advanced-box">
      <summary>Chạy riêng từng mô hình (tùy chọn)</summary>
      <div class="chip-grid">
        <label v-for="m in studio.models" :key="m.name" :for="`run-sel-${m.name}`" class="chip-check">
          <input :id="`run-sel-${m.name}`" v-model="selectedModels" :name="`run_sel_${m.name}`" type="checkbox" :value="m.name" />
          <span>{{ m.name }}</span>
        </label>
      </div>
      <button
        type="button"
        class="btn btn-sm"
        style="margin-top: 10px"
        :disabled="selectedModels.length === 0 || isRunning || !studio.connected"
        @click="handleRunBuild(false)"
      >
        Chạy {{ selectedModels.length }} mô hình đã chọn (kèm bảng phụ thuộc)
      </button>
    </details>

    <!-- Active Run Live Progress + Results -->
    <div v-if="activeRun" class="run-results">
      <div class="card progress-card" :class="`st-${activeRun.status}`">
        <div class="status-bar">
          <div class="status-title">
            <span v-if="isRunning" class="spinner" aria-hidden="true" />
            <strong>
              {{
                isRunning
                  ? currentStepText
                  : activeRun.status === 'success'
                    ? `Hoàn tất thành công (${passedModels}/${activeRun.models.length} mô hình, ${passedTests}/${activeRun.tests.length} kiểm tra)`
                    : `Chạy thất bại: ${activeRun.error || 'Xem chi tiết lỗi bên dưới'}`
              }}
            </strong>
          </div>
          <div class="row-actions">
            <span class="badge badge-accent">{{ progressPct }}%</span>
            <span class="badge">
              {{ activeRun.execution_mode === 'native_dbt' ? 'dbt Core' : 'DAG Executor' }} · {{ activeRun.duration_sec }}s
            </span>
          </div>
        </div>

        <div class="progress-track" role="progressbar" :aria-valuenow="progressPct" aria-valuemin="0" aria-valuemax="100">
          <div class="progress-fill" :class="`fill-${activeRun.status}`" :style="{ width: `${Math.max(4, progressPct)}%` }" />
        </div>

        <p v-if="isRunning && lastLogLine" class="live-ticker">
          <code>{{ lastLogLine }}</code>
        </p>
      </div>

      <div v-if="activeRun.models.length > 0" class="card" style="margin-bottom: 16px">
        <h2 class="card-title">
          Tiến độ từng mô hình ({{ passedModels }}/{{ activeRun.models.length }} hoàn thành)
        </h2>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>Mô hình</th>
                <th>Tầng</th>
                <th>Schema đích</th>
                <th>Loại</th>
                <th>Trạng thái</th>
                <th>Số dòng</th>
                <th>Thời gian</th>
                <th>Thao tác</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="m in activeRun.models"
                :key="m.name"
                :class="{ 'row-running': m.status === 'running', 'row-fail': m.status === 'fail' }"
              >
                <td><strong>{{ m.name }}</strong></td>
                <td><span class="badge">{{ m.layer }}</span></td>
                <td><code>{{ m.schema }}</code></td>
                <td class="muted">{{ m.materialized }}</td>
                <td>
                  <span v-if="m.status === 'pass'" class="badge badge-success">✓ PASS</span>
                  <span v-else-if="m.status === 'fail'" class="badge badge-danger">✕ FAIL</span>
                  <span v-else-if="m.status === 'running'" class="badge badge-accent">⟳ Đang chạy...</span>
                  <span v-else class="badge">⏳ Chờ chạy</span>
                </td>
                <td>{{ m.row_count ?? '—' }}</td>
                <td class="muted">{{ m.duration_sec > 0 ? `${m.duration_sec}s` : '—' }}</td>
                <td>
                  <button
                    v-if="m.status === 'pass'"
                    type="button"
                    class="btn btn-sm"
                    @click="handlePreview(m.schema, m.name)"
                  >
                    Xem dữ liệu
                  </button>
                  <span v-else-if="m.status === 'fail'" class="muted">{{ m.error }}</span>
                  <span v-else class="muted">—</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- Data Tests Summary -->
      <div v-if="activeRun.tests.length > 0" class="card" style="margin-bottom: 16px">
        <h2 class="card-title">Kiểm tra chất lượng dữ liệu ({{ passedTests }}/{{ activeRun.tests.length }} đạt)</h2>
        <div class="test-pills">
          <span
            v-for="t in activeRun.tests"
            :key="t.name"
            class="badge"
            :class="t.status === 'pass' ? 'badge-success' : 'badge-danger'"
          >
            {{ t.status === 'pass' ? '✓' : '✕' }} {{ t.name }}
          </span>
        </div>
      </div>

      <!-- Live Output Table Preview -->
      <div v-if="previewLoading || previewData" class="card" style="margin-bottom: 16px">
        <h2 class="card-title">
          Xem trước bảng kết quả
          <code v-if="previewData">{{ previewData.schema }}.{{ previewData.table }}</code>
          <span v-if="previewData" class="badge">{{ previewData.row_count ?? 0 }} dòng</span>
        </h2>
        <div v-if="previewLoading" class="muted">Đang tải dữ liệu...</div>
        <div v-else-if="previewData" class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th v-for="c in previewData.columns" :key="c">{{ c }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(row, ridx) in previewData.rows" :key="ridx">
                <td v-for="(cell, cidx) in row" :key="cidx">
                  <span v-if="cell === null" class="muted">NULL</span>
                  <span v-else>{{ cell }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <details class="advanced-box">
        <summary>Xem log chi tiết ({{ activeRun.logs.length }} dòng)</summary>
        <pre class="sql-box">{{ activeRun.logs.join('\n') }}</pre>
      </details>
    </div>
  </section>
</template>

<style scoped>
.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
  margin-bottom: 18px;
}
.progress-card {
  margin-bottom: 16px;
  border-left: 4px solid var(--accent);
}
.progress-card.st-success {
  border-left-color: var(--success);
}
.progress-card.st-failed {
  border-left-color: var(--danger);
}
.status-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.status-title {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.spinner {
  width: 15px;
  height: 15px;
  border-radius: 50%;
  border: 2px solid var(--accent-soft);
  border-top-color: var(--accent);
  animation: spin 0.75s linear infinite;
}
@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
.progress-track {
  width: 100%;
  height: 8px;
  border-radius: 999px;
  background: var(--surface-2);
  overflow: hidden;
}
.progress-fill {
  height: 100%;
  border-radius: 999px;
  background: var(--accent);
  transition: width 0.25s ease;
}
.progress-fill.fill-success {
  background: var(--success);
}
.progress-fill.fill-failed {
  background: var(--danger);
}
.live-ticker {
  margin-top: 8px;
  font-size: 12px;
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.row-running {
  background: var(--accent-soft);
}
.row-fail {
  background: var(--danger-soft);
}
.chip-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.chip-check {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 10px;
  border-radius: 6px;
  background: var(--surface);
  border: 1px solid var(--border);
  font-size: 13px;
  cursor: pointer;
}
.test-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
</style>
