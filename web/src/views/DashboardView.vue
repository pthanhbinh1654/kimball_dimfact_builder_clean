<script setup lang="ts">
import { ref, computed, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useConnectionStore } from '@/stores/connection'
import { listDatabases } from '@/api'

const route = useRoute()
const router = useRouter()
const conn = useConnectionStore()

const showPassword = ref(false)
const setupNoticeDismissed = ref(false)
/** 1 = user/pass, 2 = chọn database rồi kết nối */
const manualStep = ref<1 | 2>(1)
const listDbLoading = ref(false)
const listDbError = ref('')
const listedDatabases = ref<string[]>([])

const showSetupNotice = computed(
  () => route.query.setup === '1' && !conn.workspaceReady && !setupNoticeDismissed.value,
)

watch(
  () => route.query.setup,
  (val) => {
    if (val === '1') {
      setupNoticeDismissed.value = false
    }
  },
)

function dismissSetupNotice() {
  setupNoticeDismissed.value = true
  if (route.query.setup) {
    const nextQuery = { ...route.query }
    delete nextQuery.setup
    router.replace({ path: '/dashboard', query: nextQuery })
  }
}

/** Chỉ PostgreSQL — không đổi loại DB từ UI */
const manualForm = ref({
  type: 'postgres' as const,
  host: '',
  port: '5432',
  database: '',
  user: '',
  password: '',
  admin_database: '',
})

function resetManualWizard() {
  manualStep.value = 1
  manualForm.value.database = ''
  listDbError.value = ''
  listedDatabases.value = []
}

async function handleFetchDatabaseList() {
  if (listDbLoading.value || !manualForm.value.host.trim() || !manualForm.value.user.trim()) return
  listDbError.value = ''
  listDbLoading.value = true
  try {
    const payload: Record<string, unknown> = {
      type: 'postgres',
      host: manualForm.value.host.trim(),
      port: parseInt(manualForm.value.port, 10) || 5432,
      user: manualForm.value.user.trim(),
      password: manualForm.value.password,
    }
    const adm = manualForm.value.admin_database.trim()
    if (adm) payload.admin_database = adm
    const { data } = await listDatabases(payload)
    if (!data.success) {
      listDbError.value = data.error || 'Không lấy được danh sách database'
      return
    }
    const dbs = data.databases ?? []
    if (!dbs.length) {
      listDbError.value = 'Không có database nào hoặc tài khoản không xem được danh sách.'
      return
    }
    manualForm.value.database = ''
    listedDatabases.value = dbs
    manualStep.value = 2
  } catch (e: any) {
    listDbError.value = e.response?.data?.error ?? e.message ?? 'Lỗi mạng'
  } finally {
    listDbLoading.value = false
  }
}

async function handleConnect() {
  if (manualStep.value !== 2 || !manualForm.value.database || conn.loading) return
  await conn.connectManual({
    type: 'postgres',
    host: manualForm.value.host.trim(),
    port: parseInt(manualForm.value.port, 10) || 5432,
    database: manualForm.value.database,
    user: manualForm.value.user.trim(),
    password: manualForm.value.password,
  })
  if (conn.connected) resetManualWizard()
}

onMounted(async () => {
  await conn.checkStatus()
})
</script>

<template>
  <div class="page-dashboard">

    <header class="page-hdr">
      <div class="page-hdr-left">
        <h1>Tổng Quan Dự Án</h1>
        <p>Dimfact — Nền tảng sinh SQL cho Data Warehouse</p>
      </div>
    </header>

    <div v-if="showSetupNotice" class="setup-notice" role="status" aria-live="polite">
      <div class="setup-notice-body">
        <strong>Cần kết nối cơ sở dữ liệu trước khi tiếp tục.</strong>
        <span>
          Các mục Staging, Dimension, Fact, Model Files và Chạy dbt SQL yêu cầu kết nối PostgreSQL hoạt động.
          Hãy hoàn tất cấu hình bên dưới (bạn vẫn có thể xem trước <strong>Pipeline &amp; Lineage</strong> hoặc <strong>Governance</strong> ngay lúc này).
        </span>
      </div>
      <button
        type="button"
        class="setup-notice-close"
        aria-label="Đóng thông báo"
        @click="dismissSetupNotice"
      >
        ✕
      </button>
    </div>

    <section class="banner-section">
      <div class="banner-content">
        <header>
          <h2>Chào mừng đến Dimfact</h2>
          <p>Sinh staging, dimension và fact SQL cho Data Warehouse — kết hợp dbt để chạy ngay trên database.</p>
        </header>
        <ul class="action-list">
          <li>
            <button
              type="button"
              class="btn btn-primary"
              :disabled="!conn.workspaceReady"
              @click="router.push('/staging')"
            >
              Bắt đầu →
            </button>
          </li>
        </ul>
        <p v-if="!conn.workspaceReady" class="banner-setup-hint">
          Kết nối PostgreSQL bên dưới để vào Staging, Dimension, Fact và dbt-runner. Schema nguồn/đích cấu hình riêng trên từng màn hình builder.
        </p>
      </div>
    </section>

    <section class="conn-section">
      <div class="section-header-major"><h2>Kết Nối Cơ Sở Dữ Liệu</h2></div>
      <p class="conn-pg-note">Hỗ trợ <strong>PostgreSQL</strong>. Chọn database sau khi xác thực tài khoản.</p>

      <!-- Đã kết nối -->
      <div v-if="conn.connected" class="conn-ok">
        <div class="conn-ok-badge">● Đã Kết Nối</div>
        <div v-if="conn.configInfo" class="conn-info-rows">
          <div class="cir">
            <span class="cir-k">Loại DB</span>
            <span class="cir-v cir-v-type">{{ (conn.configInfo.dbtype || 'postgresql').toUpperCase() }}</span>
          </div>
          <div class="cir">
            <span class="cir-k">Máy chủ</span>
            <span class="cir-v">{{ conn.configInfo.host }}</span>
          </div>
          <div class="cir">
            <span class="cir-k">Database</span>
            <span class="cir-v">{{ conn.configInfo.database }}</span>
          </div>
          <div class="cir">
            <span class="cir-k">Schema mặc định (dbt)</span>
            <span class="cir-v">{{ conn.configInfo.schema || 'public' }}</span>
          </div>
        </div>
        <p class="conn-after-hint">
          Chọn schema nguồn và đích trong từng màn <strong>Staging</strong>, <strong>Dimension</strong> hoặc <strong>Fact</strong> khi cần.
        </p>
        <button type="button" class="btn btn-outline btn-sm" @click="conn.disconnectDb()">Ngắt kết nối</button>
      </div>

      <!-- Chưa kết nối -->
      <div v-else>
        <p class="manual-step-label">{{ manualStep === 1 ? 'Bước 1/2 — Xác thực' : 'Bước 2/2 — Chọn database' }}</p>

        <form v-if="manualStep === 1" @submit.prevent="handleFetchDatabaseList">
          <p class="dbms-hint">ℹ️ PostgreSQL: một <em>database</em> chứa nhiều <em>schema</em>. Schema dùng cho dbt sẽ chọn trên từng builder.</p>

          <div class="form-row-host-port">
            <div class="form-group fg-stretch">
              <label for="pg-host">Địa chỉ máy chủ (Host)</label>
              <input
                id="pg-host"
                v-model="manualForm.host"
                name="host"
                type="text"
                autocomplete="off"
                placeholder="127.0.0.1"
              />
            </div>
            <div class="form-group fg-port">
              <label for="pg-port">Cổng (Port)</label>
              <input
                id="pg-port"
                v-model="manualForm.port"
                name="port"
                type="text"
                inputmode="numeric"
                autocomplete="off"
                placeholder="5432"
              />
            </div>
          </div>

          <div class="form-row-equal">
            <div class="form-group fg-stretch">
              <label for="pg-user">Tên người dùng (User)</label>
              <input
                id="pg-user"
                v-model="manualForm.user"
                name="username"
                type="text"
                autocomplete="username"
                placeholder="postgres"
              />
            </div>
            <div class="form-group fg-stretch">
              <label for="pg-password">Mật khẩu</label>
              <div class="pw-wrap">
                <input
                  id="pg-password"
                  v-model="manualForm.password"
                  name="password"
                  :type="showPassword ? 'text' : 'password'"
                  autocomplete="current-password"
                  placeholder="••••••••"
                />
                <button
                  class="pw-eye"
                  type="button"
                  :aria-label="showPassword ? 'Ẩn mật khẩu' : 'Hiện mật khẩu'"
                  :title="showPassword ? 'Ẩn mật khẩu' : 'Hiện mật khẩu'"
                  @click="showPassword = !showPassword"
                >
                  {{ showPassword ? '🙈' : '👁' }}
                </button>
              </div>
            </div>
          </div>

          <div class="form-group">
            <label for="pg-admin-db">Catalog quản trị (tùy chọn)</label>
            <input
              id="pg-admin-db"
              v-model="manualForm.admin_database"
              name="admin_database"
              type="text"
              autocomplete="off"
              placeholder="postgres"
            />
            <span class="field-hint">Dùng để liệt kê database nếu không vào được catalog mặc định <code>postgres</code>.</span>
          </div>

          <div v-if="listDbError" class="conn-error-box" role="alert">⚠️ {{ listDbError }}</div>
          <button
            class="btn btn-primary btn-full"
            type="submit"
            :disabled="listDbLoading || !manualForm.host.trim() || !manualForm.user.trim()"
          >
            {{ listDbLoading ? 'Đang lấy danh sách…' : 'Lấy danh sách database' }}
          </button>
        </form>

        <form v-else @submit.prevent="handleConnect">
          <div class="form-group">
            <label for="pg-database">Chọn database</label>
            <select id="pg-database" v-model="manualForm.database" name="database">
              <option disabled value="">-- Chọn database --</option>
              <option v-for="d in listedDatabases" :key="d" :value="d">{{ d }}</option>
            </select>
          </div>
          <p class="field-hint">Catalog làm việc cho kết nối. Schema nguồn/đích thiết lập trên Staging / Dimension / Fact.</p>

          <div v-if="conn.error" class="conn-error-box" role="alert">⚠️ {{ conn.error }}</div>
          <div class="manual-step-actions">
            <button type="button" class="btn btn-outline btn-full" @click="resetManualWizard">← Quay lại</button>
            <button
              type="submit"
              class="btn btn-primary btn-full"
              :disabled="conn.loading || !manualForm.database"
            >
              {{ conn.loading ? 'Đang kết nối…' : 'Kết nối database' }}
            </button>
          </div>
        </form>
      </div>
    </section>

  </div>
</template>

<style scoped>
.page-dashboard { padding-top: 1.5em; }

.page-hdr { display: flex; align-items: flex-end; border-bottom: 4px solid var(--c-primary); padding-bottom: 1em; margin-bottom: 1.75em; }
.page-hdr h1 { font-size: 1.75em; margin-bottom: .15em; color: var(--c-text-bold); }
.page-hdr p { color: var(--c-text-muted); font-size: .85em; margin: 0; }

.setup-notice {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 16px;
  margin-bottom: 1.5em;
  border-radius: var(--radius);
  background: var(--c-badge-warning-bg);
  border: 1px solid var(--c-warning);
  color: var(--c-text-bold);
  font-size: .86em;
}
.setup-notice-body {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.setup-notice-close {
  background: none;
  border: 1px solid var(--c-border-solid);
  border-radius: var(--radius-sm);
  color: var(--c-text-bold);
  padding: 2px 8px;
  font-size: .85em;
  flex-shrink: 0;
}
.setup-notice-close:hover {
  border-color: var(--c-primary);
  color: var(--c-primary);
}

.banner-section { background: var(--c-bg-alt); border: 1px solid var(--c-border); border-radius: var(--radius); padding: 1.75em 2em; margin-bottom: 2em; display: flex; align-items: center; }
.banner-content header h2 { font-size: 1.4em; margin-bottom: .25em; }
.banner-content header p { color: var(--c-text-muted); margin-bottom: 1em; font-size: .9em; }
.action-list { display: flex; gap: 10px; list-style: none; margin: 0; padding: 0; }
.banner-setup-hint { font-size: .78em; color: var(--c-text-muted); margin-top: .75em; max-width: 46em; }

.section-header-major { margin-bottom: 1.25em; }
.section-header-major h2 { display: inline-block; font-size: .65em; font-weight: 700; text-transform: uppercase; letter-spacing: .2em; color: var(--c-text-muted); border-bottom: 2px solid var(--c-primary); padding-bottom: .4em; margin: 0; font-family: 'Open Sans', sans-serif; }

.conn-section { background: var(--c-bg-card); border: 1px solid var(--c-border); border-radius: var(--radius); padding: 1.5em; margin-bottom: 2.5em; }
.conn-pg-note { font-size: .82em; color: var(--c-text-muted); margin: 0 0 1em; }

.conn-ok-badge { display: inline-flex; align-items: center; gap: 6px; padding: 5px 12px; background: rgba(73,191,157,.16); color: var(--c-success); border-radius: 20px; font-size: .8em; font-weight: 600; margin-bottom: 1em; }
.conn-info-rows { display: flex; flex-direction: column; gap: 6px; margin-bottom: 1em; }
.cir { display: flex; align-items: baseline; gap: 8px; font-size: .83em; }
.cir-k { color: var(--c-text-muted); min-width: 155px; font-weight: 500; flex-shrink: 0; }
.cir-v { color: var(--c-text-bold); font-weight: 600; word-break: break-all; }
.cir-v-type { text-transform: uppercase; color: var(--c-primary); }
.conn-after-hint { font-size: .8em; color: var(--c-text-muted); margin: 0 0 1em; max-width: 40em; }

.manual-step-label { font-size: .72em; font-weight: 700; text-transform: uppercase; letter-spacing: .12em; color: var(--c-text-muted); margin: 0 0 .75em; }
.manual-step-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: .75em; }

.form-group { margin-bottom: .75em; }
.form-group label { display: block; font-size: .78em; font-weight: 600; color: var(--c-text-bold); margin-bottom: .3em; text-transform: uppercase; letter-spacing: .05em; }
.form-group input, .form-group select { width: 100%; padding: 8px 10px; border: 1px solid var(--c-border-solid); border-radius: 6px; background: var(--c-bg-input); color: var(--c-text-bold); font-size: .85em; box-sizing: border-box; }
.form-group input:focus, .form-group select:focus { outline: none; border-color: var(--c-primary); }

.form-row-host-port { display: grid; grid-template-columns: minmax(0, 1fr) 110px; gap: .75em; }
.form-row-equal { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: .75em; }
.fg-stretch { min-width: 0; }
.fg-port { min-width: 0; }
.pw-wrap { display: flex; align-items: center; gap: 6px; }
.pw-wrap input { flex: 1; min-width: 0; }
.pw-eye { background: var(--c-bg-input); border: 1px solid var(--c-border-solid); border-radius: 6px; padding: 6px 10px; cursor: pointer; font-size: .9em; color: var(--c-text-bold); flex-shrink: 0; }
.pw-eye:hover { border-color: var(--c-primary); }

.field-hint { font-size: .75em; color: var(--c-text-muted); margin-top: 3px; display: block; }
.dbms-hint { font-size: .8em; color: var(--c-text); background: var(--c-bg-alt); border-left: 3px solid var(--c-primary); padding: 8px 12px; border-radius: 0 4px 4px 0; margin-bottom: 1em; }
.conn-error-box { background: rgba(245,106,106,.12); border: 1px solid var(--c-danger); border-radius: 6px; padding: 8px 12px; color: var(--c-danger); font-size: .84em; margin-bottom: .75em; }
.btn-full { width: 100%; margin-top: .35em; }
.btn-sm { padding: 5px 12px; font-size: .8em; }

@media (max-width: 640px) {
  .form-row-host-port,
  .form-row-equal,
  .manual-step-actions {
    grid-template-columns: 1fr;
  }
  .banner-section {
    padding: 1.25em;
  }
}
</style>
