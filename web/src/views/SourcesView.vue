<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { extractApiError, sourcesApi, type SavedProfile, type TableDetail } from '@/api/v2'
import { useStudioStore } from '@/stores/studio'

const router = useRouter()
const studio = useStudioStore()

const showConnectForm = ref(false)
const connecting = ref(false)
const errorMsg = ref('')
const successMsg = ref('')

const form = ref({
  db_type: 'postgres',
  host: '127.0.0.1',
  port: 5432,
  database: '',
  user: '',
  password: '',
  staging_schema: 'analytics_stg',
  target_schema: 'analytics_dw',
  profile_name: '',
})

const searchTable = ref('')
const selectedTable = ref('')
const tableDetail = ref<TableDetail | null>(null)
const loadingDetail = ref(false)

watch(
  () => form.value.db_type,
  (val) => {
    form.value.port = val === 'mysql' ? 3306 : 5432
  },
)

const filteredTables = computed(() => {
  const q = searchTable.value.trim().toLowerCase()
  if (!q) return studio.tables
  return studio.tables.filter((t) => t.name.toLowerCase().includes(q))
})

watch(
  [
    () => studio.connection?.db_type,
    () => studio.connection?.database,
    () => studio.activeSchema,
    () => studio.tables,
  ],
  ([dbType, database, schema, list], prev) => {
    const contextChanged =
      !prev || dbType !== prev[0] || database !== prev[1] || schema !== prev[2]
    const first = list[0]
    if (first && (contextChanged || !selectedTable.value || !list.some((t) => t.name === selectedTable.value))) {
      tableDetail.value = null
      selectTable(first.name)
    } else if (list.length === 0) {
      selectedTable.value = ''
      tableDetail.value = null
    }
  },
  { immediate: true },
)

function applyProfile(p: SavedProfile) {
  form.value.db_type = p.db_type
  form.value.host = p.host
  form.value.port = p.port
  form.value.database = p.database
  form.value.user = p.user
  form.value.target_schema = p.target_schema || 'analytics_dw'
  form.value.profile_name = p.name
  form.value.password = ''
  errorMsg.value = ''
}

async function handleConnect() {
  errorMsg.value = ''
  successMsg.value = ''
  connecting.value = true
  try {
    const { data } = await sourcesApi.connect({ ...form.value })
    await studio.setConnected(data.connection, data.schemas)
    showConnectForm.value = false
    successMsg.value = `Đã kết nối tới ${data.connection.database} (${data.connection.latency_ms ?? 0}ms).`
  } catch (err) {
    errorMsg.value = extractApiError(err)
  } finally {
    connecting.value = false
  }
}

async function handleQuickDemo(dbType: 'postgres' | 'mysql') {
  errorMsg.value = ''
  successMsg.value = ''
  connecting.value = true
  try {
    const { data } = await sourcesApi.quickDemo(dbType)
    await studio.setConnected(data.connection, data.schemas)
    showConnectForm.value = false
    successMsg.value = `Đã kết nối dữ liệu mẫu ${dbType === 'postgres' ? 'PostgreSQL 15' : 'MySQL 8'} (5 bảng bán hàng).`
  } catch (err) {
    errorMsg.value = extractApiError(err)
  } finally {
    connecting.value = false
  }
}

async function handleDisconnect() {
  await studio.disconnect()
  tableDetail.value = null
  selectedTable.value = ''
  showConnectForm.value = false
}

async function handleSchemaChange(evt: Event) {
  const val = (evt.target as HTMLSelectElement).value
  tableDetail.value = null
  selectedTable.value = ''
  await studio.loadTables(val)
}

async function selectTable(name: string) {
  if (!studio.activeSchema || !name) return
  selectedTable.value = name
  loadingDetail.value = true
  errorMsg.value = ''
  try {
    const { data } = await sourcesApi.tableDetail(studio.activeSchema, name, 10)
    tableDetail.value = data
  } catch (err) {
    errorMsg.value = extractApiError(err)
  } finally {
    loadingDetail.value = false
  }
}
</script>

<template>
  <section class="sources-page">
    <div class="page-head">
      <div>
        <h1>1. Nguồn dữ liệu</h1>
        <p class="muted">Kết nối cơ sở dữ liệu nguồn (PostgreSQL / MySQL), xem cấu trúc bảng và dữ liệu thật trước khi tạo mô hình.</p>
      </div>
      <div v-if="studio.connected" class="row-actions">
        <button type="button" class="btn btn-sm" @click="showConnectForm = !showConnectForm">
          {{ showConnectForm ? 'Đóng form kết nối' : 'Đổi kết nối DB' }}
        </button>
        <button type="button" class="btn btn-sm btn-danger" @click="handleDisconnect">Ngắt kết nối</button>
        <button type="button" class="btn btn-primary" @click="router.push('/models')">
          Tiếp tục: Tạo Mô hình →
        </button>
      </div>
    </div>

    <div v-if="errorMsg" class="alert alert-error" role="alert">{{ errorMsg }}</div>
    <div v-if="successMsg" class="alert alert-success">{{ successMsg }}</div>

    <!-- Connection Form (shown when disconnected or switching DB) -->
    <div v-if="!studio.connected || showConnectForm" class="grid-2 connect-grid">
      <form class="card" @submit.prevent="handleConnect">
        <h2 class="card-title">Kết nối Cơ sở dữ liệu</h2>

        <div class="field">
          <label for="src-db-type">Hệ quản trị cơ sở dữ liệu</label>
          <select id="src-db-type" v-model="form.db_type" name="db_type">
            <option value="postgres">PostgreSQL</option>
            <option value="mysql">MySQL / MariaDB</option>
          </select>
        </div>

        <div class="row-2">
          <div class="field">
            <label for="src-host">Máy chủ (Host)</label>
            <input id="src-host" v-model="form.host" name="host" type="text" required placeholder="127.0.0.1" />
          </div>
          <div class="field">
            <label for="src-port">Cổng (Port)</label>
            <input id="src-port" v-model.number="form.port" name="port" type="number" required />
          </div>
        </div>

        <div class="field">
          <label for="src-database">Tên Database</label>
          <input id="src-database" v-model="form.database" name="database" type="text" required placeholder="shop_analytics" />
        </div>

        <div class="row-2">
          <div class="field">
            <label for="src-user">Tài khoản</label>
            <input
              id="src-user"
              v-model="form.user"
              name="user"
              type="text"
              autocomplete="username"
              required
              placeholder="dimfact_v2"
            />
          </div>
          <div class="field">
            <label for="src-password">Mật khẩu</label>
            <input
              id="src-password"
              v-model="form.password"
              name="password"
              type="password"
              autocomplete="new-password"
              placeholder="••••••••"
            />
          </div>
        </div>

        <details class="advanced-box">
          <summary>Nâng cao: Schema đầu ra (Staging &amp; Data Warehouse)</summary>
          <div class="row-2">
            <div class="field">
              <label for="src-stg-schema">Schema Staging</label>
              <input id="src-stg-schema" v-model="form.staging_schema" name="staging_schema" type="text" />
            </div>
            <div class="field">
              <label for="src-dw-schema">Schema Marts (DW)</label>
              <input id="src-dw-schema" v-model="form.target_schema" name="target_schema" type="text" />
            </div>
          </div>
        </details>

        <button type="submit" class="btn btn-primary" :disabled="connecting">
          {{ connecting ? 'Đang kiểm tra kết nối...' : 'Kiểm tra & Kết nối' }}
        </button>
      </form>

      <div class="side-stack">
        <div class="card">
          <h2 class="card-title">Dùng thử ngay với Dữ liệu Mẫu</h2>
          <p class="muted" style="margin-bottom: 12px">
            Kết nối 1 bấm tới cơ sở dữ liệu bán hàng mẫu (5 bảng: khách hàng, sản phẩm, danh mục, đơn hàng, chi tiết đơn).
          </p>
          <div class="row-actions">
            <button type="button" class="btn btn-primary" :disabled="connecting" @click="handleQuickDemo('postgres')">
              Demo PostgreSQL 15
            </button>
            <button type="button" class="btn" :disabled="connecting" @click="handleQuickDemo('mysql')">
              Demo MySQL 8
            </button>
          </div>
        </div>

        <div v-if="studio.savedProfiles.length > 0" class="card">
          <h2 class="card-title">Hồ sơ đã dùng gần đây</h2>
          <p class="muted" style="margin-bottom: 10px">Chỉ lưu thông tin máy chủ, không lưu mật khẩu.</p>
          <div class="profile-list">
            <button
              v-for="p in studio.savedProfiles"
              :key="p.name"
              type="button"
              class="profile-item"
              @click="applyProfile(p)"
            >
              <strong>{{ p.name }}</strong>
              <span class="muted">{{ p.db_type.toUpperCase() }} · {{ p.host }}:{{ p.port }}/{{ p.database }}</span>
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- Connected Explorer -->
    <div v-if="studio.connected && studio.connection" class="explorer-grid">
      <aside class="card explorer-side">
        <div class="conn-meta">
          <span class="badge badge-success">{{ studio.connection.db_type.toUpperCase() }}</span>
          <span class="badge">{{ studio.connection.execution_mode === 'native_dbt' ? 'dbt Core' : 'DAG Executor' }}</span>
        </div>

        <div class="field" style="margin-top: 10px">
          <label for="explorer-schema">Schema nguồn</label>
          <select id="explorer-schema" :value="studio.activeSchema" name="active_schema" @change="handleSchemaChange">
            <option v-for="s in studio.schemas" :key="s" :value="s">{{ s }}</option>
          </select>
        </div>

        <div class="field">
          <label for="explorer-search">Tìm bảng ({{ studio.tables.length }})</label>
          <input id="explorer-search" v-model="searchTable" name="search_table" type="search" placeholder="Nhập tên bảng..." />
        </div>

        <ul class="table-list">
          <li v-for="t in filteredTables" :key="t.name">
            <button
              type="button"
              class="tbl-btn"
              :class="{ active: selectedTable === t.name }"
              @click="selectTable(t.name)"
            >
              <span class="tbl-name">{{ t.name }}</span>
              <span class="badge">{{ t.row_count ?? 'view' }}</span>
            </button>
          </li>
        </ul>
      </aside>

      <div class="card explorer-main">
        <div v-if="loadingDetail" class="muted">Đang đọc cấu trúc &amp; dữ liệu mẫu...</div>
        <template v-else-if="tableDetail">
          <div class="detail-head">
            <div>
              <h2>{{ tableDetail.schema }}.{{ tableDetail.table }}</h2>
              <div class="row-actions" style="margin-top: 6px">
                <span class="badge badge-accent">
                  Gợi ý: {{ tableDetail.role_hint === 'fact' ? 'Bảng Giao dịch (Fact)' : 'Bảng Danh mục (Dimension)' }}
                </span>
                <span v-if="tableDetail.suggested_pk" class="badge badge-success">
                  Khóa chính: {{ tableDetail.suggested_pk }}
                </span>
                <span v-if="tableDetail.suggested_date" class="badge">
                  Cột ngày: {{ tableDetail.suggested_date }}
                </span>
                <span v-if="tableDetail.suggested_soft_delete" class="badge badge-warning">
                  Xóa mềm: {{ tableDetail.suggested_soft_delete }}
                </span>
                <span
                  v-for="(p, pi) in (tableDetail.polymorphic_candidates || [])"
                  :key="pi"
                  class="badge badge-accent"
                >
                  Polymorphic: {{ p.type_column }} → {{ p.fk_column }}
                  <template v-if="p.distinct_values.length"> ({{ p.distinct_values.join(', ') }})</template>
                </span>
                <span class="badge">{{ tableDetail.preview.row_count ?? 0 }} dòng</span>
              </div>
            </div>
          </div>

          <h3 class="sub-heading">Cấu trúc cột ({{ tableDetail.columns.length }} cột)</h3>
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Cột gốc</th>
                  <th>Tên chuẩn hóa</th>
                  <th>Kiểu dữ liệu</th>
                  <th>Đặc tính</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="col in tableDetail.columns" :key="col.name">
                  <td><strong>{{ col.name }}</strong></td>
                  <td><code>{{ col.suggested_name }}</code></td>
                  <td class="muted">{{ col.type }}</td>
                  <td>
                    <span v-if="col.is_pk" class="badge badge-success">PK</span>
                    <span v-else-if="col.is_date" class="badge badge-accent">Ngày</span>
                    <span v-else-if="col.is_numeric" class="badge badge-warning">Số liệu</span>
                    <span v-else class="muted">{{ col.nullable ? 'Cho phép trống' : 'Bắt buộc' }}</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <h3 class="sub-heading">Xem trước dữ liệu thật ({{ tableDetail.preview.rows.length }} dòng đầu)</h3>
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th v-for="c in tableDetail.preview.columns" :key="c">{{ c }}</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(row, idx) in tableDetail.preview.rows" :key="idx">
                  <td v-for="(cell, cidx) in row" :key="cidx">
                    <span v-if="cell === null" class="muted">NULL</span>
                    <span v-else>{{ cell }}</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
        <div v-else class="muted">Chọn một bảng ở cột bên trái để xem cấu trúc và dữ liệu mẫu.</div>
      </div>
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
.connect-grid {
  margin-bottom: 18px;
}
.row-2 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.side-stack {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.profile-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.profile-item {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  padding: 9px 12px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text);
  cursor: pointer;
  text-align: left;
}
.profile-item:hover {
  border-color: var(--accent);
}
.explorer-grid {
  display: grid;
  grid-template-columns: 290px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}
.conn-meta {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.table-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-height: 440px;
  overflow-y: auto;
}
.tbl-btn {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid transparent;
  background: transparent;
  color: var(--text);
  cursor: pointer;
  font-size: 13.5px;
}
.tbl-btn:hover {
  background: var(--surface-2);
}
.tbl-btn.active {
  background: var(--accent-soft);
  border-color: var(--accent);
  color: var(--accent);
  font-weight: 600;
}
.tbl-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.sub-heading {
  font-size: 14px;
  margin: 18px 0 8px;
}
@media (max-width: 900px) {
  .explorer-grid {
    grid-template-columns: 1fr;
  }
}
</style>
