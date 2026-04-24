<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { useConnectionStore } from '@/stores/connection'
import { listDatabases } from '@/api'

const router = useRouter()
const conn = useConnectionStore()

const showPassword = ref(false)
/** 1 = user/pass, 2 = chọn database rồi kết nối */
const manualStep = ref<1 | 2>(1)
const listDbLoading = ref(false)
const listDbError = ref('')
const listedDatabases = ref<string[]>([])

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
  if (manualStep.value !== 2 || !manualForm.value.database) return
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

    <section class="banner-section">
      <div class="banner-content">
        <header>
          <h2>Chào mừng đến Dimfact</h2>
          <p>Sinh staging, dimension và fact SQL cho Data Warehouse — kết hợp dbt để chạy ngay trên database.</p>
        </header>
        <ul class="action-list">
          <li>
            <button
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
            <span class="cir-v cir-v-type">POSTGRESQL</span>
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
        <button class="btn btn-outline btn-sm" @click="conn.disconnectDb()">Ngắt kết nối</button>
      </div>

      <!-- Chưa kết nối -->
      <div v-else>
        <p class="manual-step-label">{{ manualStep === 1 ? 'Bước 1/2 — Xác thực' : 'Bước 2/2 — Chọn database' }}</p>

        <div v-if="manualStep === 1">
          <p class="dbms-hint">ℹ️ PostgreSQL: một <em>database</em> chứa nhiều <em>schema</em>. Schema dùng cho dbt sẽ chọn trên từng builder.</p>

          <div class="form-row-2">
            <div class="form-group fg-stretch">
              <label>Địa chỉ máy chủ (Host)</label>
              <input v-model="manualForm.host" placeholder="192.168.1.100" />
            </div>
            <div class="form-group fg-port">
              <label>Cổng (Port)</label>
              <input v-model="manualForm.port" placeholder="5432" />
            </div>
          </div>

          <div class="form-row-2">
            <div class="form-group fg-stretch">
              <label>Tên người dùng (User)</label>
              <input v-model="manualForm.user" placeholder="postgres" />
            </div>
            <div class="form-group fg-stretch">
              <label>Mật khẩu</label>
              <div class="pw-wrap">
                <input :type="showPassword ? 'text' : 'password'" v-model="manualForm.password" placeholder="••••••••" />
                <button class="pw-eye" type="button" @click="showPassword = !showPassword">{{ showPassword ? '🙈' : '👁' }}</button>
              </div>
            </div>
          </div>

          <div class="form-group">
            <label>Catalog quản trị (tùy chọn)</label>
            <input v-model="manualForm.admin_database" placeholder="postgres" />
            <span class="field-hint">Dùng để liệt kê database nếu không vào được catalog mặc định <code>postgres</code>.</span>
          </div>

          <div v-if="listDbError" class="conn-error-box">⚠️ {{ listDbError }}</div>
          <button
            class="btn btn-primary btn-full"
            type="button"
            :disabled="listDbLoading || !manualForm.host.trim() || !manualForm.user.trim()"
            @click="handleFetchDatabaseList"
          >
            {{ listDbLoading ? 'Đang lấy danh sách…' : 'Lấy danh sách database' }}
          </button>
        </div>

        <div v-else>
          <div class="form-group">
            <label>Chọn database</label>
            <select v-model="manualForm.database">
              <option disabled value="">-- Chọn database --</option>
              <option v-for="d in listedDatabases" :key="d" :value="d">{{ d }}</option>
            </select>
          </div>
          <p class="field-hint">Catalog làm việc cho kết nối. Schema nguồn/đích thiết lập trên Staging / Dimension / Fact.</p>

          <div v-if="conn.error" class="conn-error-box">⚠️ {{ conn.error }}</div>
          <div class="manual-step-actions">
            <button type="button" class="btn btn-outline btn-full" @click="resetManualWizard">← Quay lại</button>
            <button
              type="button"
              class="btn btn-primary btn-full"
              :disabled="conn.loading || !manualForm.database"
              @click="handleConnect"
            >
              {{ conn.loading ? 'Đang kết nối…' : 'Kết nối database' }}
            </button>
          </div>
        </div>
      </div>
    </section>

  </div>
</template>

<style scoped>
.page-dashboard { padding-top: 1.5em; }

.page-hdr { display: flex; align-items: flex-end; border-bottom: 4px solid var(--c-primary); padding-bottom: 1em; margin-bottom: 2em; }
.page-hdr h1 { font-size: 1.75em; margin-bottom: .15em; color: var(--c-text-bold, #3d4449); }
.page-hdr p { color: var(--c-text-muted); font-size: .85em; margin: 0; }

.banner-section { background: var(--c-bg-alt); border: 1px solid var(--c-border); border-radius: var(--radius); padding: 2em 2.5em; margin-bottom: 2.5em; display: flex; align-items: center; }
.banner-content header h2 { font-size: 1.4em; margin-bottom: .25em; }
.banner-content header p { color: var(--c-text-muted); margin-bottom: 1em; font-size: .9em; }
.action-list { display: flex; gap: 10px; list-style: none; margin: 0; padding: 0; }
.banner-setup-hint { font-size: .78em; color: var(--c-text-muted); margin-top: .75em; max-width: 42em; }

.section-header-major { margin-bottom: 1.25em; }
.section-header-major h2 { display: inline-block; font-size: .65em; font-weight: 700; text-transform: uppercase; letter-spacing: .2em; color: var(--c-text-muted); border-bottom: 2px solid var(--c-primary); padding-bottom: .4em; margin: 0; font-family: 'Open Sans', sans-serif; }

.conn-section { background: var(--c-bg-card); border: 1px solid var(--c-border); border-radius: var(--radius); padding: 1.5em; margin-bottom: 2.5em; }
.conn-pg-note { font-size: .82em; color: var(--c-text-muted); margin: 0 0 1em; }

.conn-ok-badge { display: inline-flex; align-items: center; gap: 6px; padding: 5px 12px; background: rgba(73,191,157,.12); color: var(--c-success); border-radius: 20px; font-size: .8em; font-weight: 600; margin-bottom: 1em; }
.conn-info-rows { display: flex; flex-direction: column; gap: 6px; margin-bottom: 1em; }
.cir { display: flex; align-items: baseline; gap: 8px; font-size: .83em; }
.cir-k { color: var(--c-text-muted); min-width: 80px; font-weight: 500; }
.cir-v { color: var(--c-text-bold); font-weight: 600; word-break: break-all; }
.cir-v-type { text-transform: uppercase; color: var(--c-primary); }
.conn-after-hint { font-size: .8em; color: var(--c-text-muted); margin: 0 0 1em; max-width: 40em; }

.manual-step-label { font-size: .72em; font-weight: 700; text-transform: uppercase; letter-spacing: .12em; color: var(--c-text-muted); margin: 0 0 .75em; }
.manual-step-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: .75em; }

.form-group { margin-bottom: .75em; }
.form-group label { display: block; font-size: .78em; font-weight: 600; color: var(--c-text-bold); margin-bottom: .3em; text-transform: uppercase; letter-spacing: .05em; }
.form-group input, .form-group select { width: 100%; padding: 7px 10px; border: 1px solid var(--c-border); border-radius: 6px; background: var(--c-bg); color: var(--c-text-bold); font-size: .85em; box-sizing: border-box; }
.form-group input:focus, .form-group select:focus { outline: none; border-color: var(--c-primary); }
.form-row-2 { display: grid; grid-template-columns: 1fr auto; gap: .5em; }
.fg-stretch { min-width: 0; }
.fg-port { width: 80px; }
.pw-wrap { display: flex; align-items: center; gap: 6px; }
.pw-wrap input { flex: 1; }
.pw-eye { background: none; border: 1px solid var(--c-border); border-radius: 6px; padding: 5px 8px; cursor: pointer; font-size: .9em; color: var(--c-text-muted); flex-shrink: 0; }
.field-hint { font-size: .72em; color: var(--c-text-muted); margin-top: 3px; display: block; }
.dbms-hint { font-size: .78em; color: var(--c-text-muted); background: var(--c-bg-alt); border-left: 3px solid var(--c-primary); padding: 6px 10px; border-radius: 0 4px 4px 0; margin-bottom: .75em; }
.conn-error-box { background: rgba(245,106,106,.08); border: 1px solid rgba(245,106,106,.3); border-radius: 6px; padding: 8px 12px; color: var(--c-danger); font-size: .82em; margin-bottom: .75em; }
.btn-full { width: 100%; margin-top: .25em; }
.btn-sm { padding: 5px 12px; font-size: .8em; }
</style>
