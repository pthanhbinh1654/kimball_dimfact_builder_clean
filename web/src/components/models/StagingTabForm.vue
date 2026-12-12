<script setup lang="ts">
import HelpTip from '@/components/HelpTip.vue'
import StagingOverrides from '@/components/StagingOverrides.vue'
import type { ModelsState } from '@/composables/useModelsState'

const { ms } = defineProps<{ ms: ModelsState }>()
</script>

<template>
  <div>
    <h2 class="card-title">
      Sinh hàng loạt Staging
      <HelpTip
        text="Staging là lớp làm sạch 1-1 từ bảng gốc: chuẩn hóa tên cột đồng nhất và kiểm tra khóa chính, chưa gộp nhiều bảng."
        example="VD: raw_shop.customers → stg_shop__customers"
      />
    </h2>

    <div class="row-actions" style="margin-bottom: 10px">
      <button type="button" class="btn btn-sm" @click="ms.toggleAllSourceTables(true)">Chọn tất cả</button>
      <button type="button" class="btn btn-sm" @click="ms.toggleAllSourceTables(false)">Bỏ chọn</button>
      <span class="muted">Đã chọn {{ ms.selectedSourceTables.value.length }}/{{ ms.studio.tables.length }} bảng</span>
    </div>

    <div class="check-list">
      <label v-for="t in ms.studio.tables" :key="t.name" :for="`stg-tbl-${t.name}`" class="check-row">
        <input :id="`stg-tbl-${t.name}`" v-model="ms.selectedSourceTables.value" :name="`stg_tbl_${t.name}`" type="checkbox" :value="t.name" />
        <span>{{ t.name }}</span>
        <span class="badge">{{ t.row_count ?? 'view' }}</span>
      </label>
      <p v-if="ms.studio.tables.length === 0" class="muted">Chưa có bảng nguồn. Hãy kết nối DB ở Bước 1.</p>
    </div>

    <div class="toggle-stack">
      <label for="stg-opt-snake" class="toggle-line">
        <input id="stg-opt-snake" v-model="ms.normalizeSnake.value" name="normalize_snake" type="checkbox" />
        <span>Tự động chuẩn hóa tên cột sang <code>snake_case</code> (VD: <code>FullName</code> → <code>full_name</code>)</span>
      </label>
      <label for="stg-opt-pk" class="toggle-line">
        <input id="stg-opt-pk" v-model="ms.addPkTests.value" name="add_pk_tests" type="checkbox" />
        <span>Tự động thêm kiểm tra <code>unique</code> + <code>not_null</code> cho khóa chính</span>
      </label>
    </div>

    <details class="advanced-box">
      <summary>Nâng cao: Xử lý DB thực tế (Loại trùng, Xóa mềm, Tên nguồn)</summary>
      <div class="toggle-stack">
        <label for="stg-opt-dedup" class="toggle-line">
          <input id="stg-opt-dedup" v-model="ms.autoDedup.value" name="auto_dedup" type="checkbox" />
          <span>Tự động loại dòng trùng khóa chính (giữ dòng mới nhất theo cột ngày)</span>
        </label>
        <label for="stg-opt-sd" class="toggle-line">
          <input id="stg-opt-sd" v-model="ms.detectSoftDelete.value" name="detect_soft_delete" type="checkbox" />
          <span>Chuẩn hóa cột xóa mềm (<code>deleted_at</code> → <code>is_deleted</code>)</span>
        </label>
        <label v-if="ms.detectSoftDelete.value" for="stg-opt-fdel" class="toggle-line">
          <input id="stg-opt-fdel" v-model="ms.filterDeleted.value" name="filter_deleted" type="checkbox" />
          <span>Lọc bỏ các dòng đã bị xóa mềm khỏi Staging</span>
        </label>
      </div>
      <div class="grid-2">
        <div class="field">
          <label for="stg-source-name">Tên nhóm nguồn (source_name)</label>
          <input id="stg-source-name" v-model="ms.stgSourceName.value" name="source_name" type="text" />
        </div>
        <div class="field">
          <label for="stg-mat">Kiểu lưu trữ</label>
          <select id="stg-mat" v-model="ms.stgMaterialized.value" name="materialized">
            <option value="view">View (Khuyên dùng - nhẹ)</option>
            <option value="table">Table</option>
          </select>
        </div>
      </div>
      <StagingOverrides
        v-model:overrides="ms.stagingOverrides.value"
        :schema="ms.studio.activeSchema"
        :selected-tables="ms.selectedSourceTables.value"
      />
    </details>

    <button
      type="button"
      class="btn btn-primary"
      :disabled="!ms.studio.connected || ms.selectedSourceTables.value.length === 0 || ms.busy.value"
      @click="ms.handleBulkStaging"
    >
      {{ ms.busy.value ? 'Đang sinh mã...' : `Sinh hàng loạt ${ms.selectedSourceTables.value.length} bảng Staging` }}
    </button>
  </div>
</template>
