<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { sourcesApi, type ColumnMeta, type StagingTableOverride } from '@/api/v2'

const props = defineProps<{
  schema: string
  selectedTables: string[]
  overrides: Record<string, StagingTableOverride>
}>()

const emit = defineEmits<{
  'update:overrides': [value: Record<string, StagingTableOverride>]
}>()

const activeTable = ref('')
const cols = ref<ColumnMeta[]>([])
const loading = ref(false)
const currentOverride = computed(() => (activeTable.value ? props.overrides[activeTable.value] || null : null))

watch(
  () => props.selectedTables,
  (list) => {
    if (activeTable.value && !list.includes(activeTable.value)) {
      activeTable.value = ''
      cols.value = []
    }
  },
)

async function pickTable(tableName: string) {
  activeTable.value = tableName
  if (!tableName || !props.schema) {
    cols.value = []
    return
  }
  loading.value = true
  try {
    const { data } = await sourcesApi.tableDetail(props.schema, tableName, 1)
    cols.value = data.columns
    if (!props.overrides[tableName]) {
      const pks = data.primary_keys.length > 0 ? data.primary_keys : data.suggested_pk ? [data.suggested_pk] : []
      emit('update:overrides', {
        ...props.overrides,
        [tableName]: {
          name: tableName,
          pk_columns: pks,
          dedup_keys: [...pks],
          dedup_order_by: data.suggested_date || '',
          soft_delete_column: data.suggested_soft_delete || '',
          where_clause: '',
        },
      })
    }
  } finally {
    loading.value = false
  }
}

function patchCurrent(patch: Partial<StagingTableOverride>) {
  const t = activeTable.value
  const cur = props.overrides[t]
  if (!t || !cur) return
  emit('update:overrides', { ...props.overrides, [t]: { ...cur, ...patch } })
}

function togglePk(colName: string) {
  const cur = props.overrides[activeTable.value]
  if (!cur) return
  const next = cur.pk_columns.includes(colName)
    ? cur.pk_columns.filter((x) => x !== colName)
    : [...cur.pk_columns, colName]
  patchCurrent({ pk_columns: next, dedup_keys: next })
}

function clearOverride(tableName: string) {
  const next = { ...props.overrides }
  delete next[tableName]
  emit('update:overrides', next)
  if (activeTable.value === tableName) {
    activeTable.value = ''
    cols.value = []
  }
}
</script>

<template>
  <div class="ov-wrap">
    <div class="ov-head">
      <label for="stg-ov-table">Tùy chỉnh khóa &amp; loại trùng từng bảng (ngoại lệ)</label>
      <select
        id="stg-ov-table"
        :value="activeTable"
        name="stg_ov_table"
        @change="pickTable(($event.target as HTMLSelectElement).value)"
      >
        <option value="">-- Chọn bảng để chỉnh tay --</option>
        <option v-for="t in selectedTables" :key="t" :value="t">
          {{ t }} {{ overrides[t] ? '(Đã tùy chỉnh)' : '' }}
        </option>
      </select>
    </div>

    <p v-if="loading" class="muted" style="font-size: 12px">Đang tải cột...</p>

    <div v-else-if="activeTable && currentOverride" class="ov-card">
      <div class="ov-top">
        <strong>{{ activeTable }}</strong>
        <button type="button" class="btn btn-sm btn-danger" @click="clearOverride(activeTable)">
          Đặt lại mặc định
        </button>
      </div>

      <div class="ov-field">
        <span class="ov-label">Khóa chính / Khóa ghép (chọn 1 hoặc nhiều cột)</span>
        <div class="chip-grid">
          <label v-for="c in cols" :key="c.name" :for="`ov-pk-${c.name}`" class="chip-check">
            <input
              :id="`ov-pk-${c.name}`"
              type="checkbox"
              :checked="currentOverride.pk_columns.includes(c.name)"
              @change="togglePk(c.name)"
            />
            <span>{{ c.name }}</span>
          </label>
        </div>
      </div>

      <div class="ov-grid">
        <div class="ov-field">
          <label for="ov-ord">Sắp xếp dòng mới nhất theo cột</label>
          <select
            id="ov-ord"
            :value="currentOverride.dedup_order_by"
            name="ov_ord"
            @change="patchCurrent({ dedup_order_by: ($event.target as HTMLSelectElement).value })"
          >
            <option value="">Mặc định theo khóa</option>
            <option v-for="c in cols" :key="c.name" :value="c.name">{{ c.name }}</option>
          </select>
        </div>
        <div class="ov-field">
          <label for="ov-sd">Cột xóa mềm</label>
          <select
            id="ov-sd"
            :value="currentOverride.soft_delete_column"
            name="ov_sd"
            @change="patchCurrent({ soft_delete_column: ($event.target as HTMLSelectElement).value })"
          >
            <option value="">Không có</option>
            <option v-for="c in cols" :key="c.name" :value="c.name">{{ c.name }}</option>
          </select>
        </div>
      </div>

      <div class="ov-field">
        <label for="ov-where">Lọc WHERE riêng cho bảng này (tùy chọn)</label>
        <input
          id="ov-where"
          :value="currentOverride.where_clause"
          name="ov_where"
          type="text"
          placeholder="VD: amount > 0"
          @input="patchCurrent({ where_clause: ($event.target as HTMLInputElement).value })"
        />
      </div>
    </div>
  </div>
</template>

<style scoped>
.ov-wrap {
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px dashed var(--border);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.ov-head {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.ov-head label,
.ov-label,
.ov-field label {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-muted);
}
.ov-card {
  padding: 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--surface);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.ov-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.ov-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}
.ov-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.ov-field select,
.ov-field input {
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
