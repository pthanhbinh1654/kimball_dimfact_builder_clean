<script setup lang="ts">
import ModelBlueprint from '@/components/ModelBlueprint.vue'
import type { ModelsState } from '@/composables/useModelsState'

const { ms } = defineProps<{ ms: ModelsState }>()
</script>

<template>
  <div class="right-col">
    <div class="card">
      <div class="preview-head">
        <div class="preview-tabs" role="tablist" aria-label="Chế độ xem trước">
          <button
            type="button"
            role="tab"
            class="ptab"
            :aria-selected="ms.previewTab.value === 'visual'"
            :class="{ active: ms.previewTab.value === 'visual' }"
            @click="ms.previewTab.value = 'visual'"
          >
            Sơ đồ trực quan
          </button>
          <button
            type="button"
            role="tab"
            class="ptab"
            :aria-selected="ms.previewTab.value === 'sql'"
            :class="{ active: ms.previewTab.value === 'sql' }"
            @click="ms.previewTab.value = 'sql'"
          >
            Mã SQL dbt
          </button>
        </div>
      </div>

      <ModelBlueprint
        v-if="ms.previewTab.value === 'visual'"
        :mode="ms.activeTab.value"
        :source-schema="ms.studio.activeSchema"
        :source-name="ms.stgSourceName.value"
        :selected-tables="ms.selectedSourceTables.value"
        :normalize-snake="ms.normalizeSnake.value"
        :add-pk-tests="ms.addPkTests.value"
        :auto-dedup="ms.autoDedup.value"
        :detect-soft-delete="ms.detectSoftDelete.value"
        :dim-name="ms.dimName.value"
        :dim-staging="ms.dimStaging.value"
        :dim-bks="ms.dimAllBks.value"
        :dim-attrs="ms.dimAttrs.value"
        :dim-joins="ms.dimJoins.value"
        :dim-unknown-row="ms.dimUnknownRow.value"
        :dim-scd2="ms.dimScd2.value"
        :fct-name="ms.fctName.value"
        :fct-staging="ms.fctStaging.value"
        :fct-grains="ms.fctAllGrains.value"
        :fct-measures="ms.fctMeasures.value"
        :fct-joins="ms.fctJoins.value"
        :fct-event-date="ms.fctEventDate.value"
        :fct-lookups="ms.fctLookups.value"
        :fct-coalesce-unknown="ms.fctCoalesceUnknown.value"
        :fct-is-factless="ms.fctIsFactless.value"
        :fct-incremental="ms.fctIncremental.value"
        :fct-incr-col="ms.fctIncrCol.value"
      />

      <template v-else>
        <div v-if="ms.previewSql.value" class="sql-toolbar">
          <span class="muted">{{ ms.previewTitle.value }}</span>
          <div v-if="ms.previewTarget.value" class="row-actions">
            <button v-if="!ms.editingSql.value" type="button" class="btn btn-sm" @click="ms.startManualSqlEdit">
              ✏️ Sửa SQL thủ công
            </button>
            <template v-else>
              <button type="button" class="btn btn-sm btn-primary" :disabled="ms.busy.value" @click="ms.saveManualSqlEdit">
                Lưu SQL thủ công
              </button>
              <button type="button" class="btn btn-sm" @click="ms.editingSql.value = false">Hủy</button>
            </template>
          </div>
        </div>
        <textarea
          v-if="ms.editingSql.value"
          id="manual-sql-editor"
          v-model="ms.editedSql.value"
          name="manual_sql_editor"
          aria-label="Trình chỉnh sửa SQL thủ công"
          class="sql-box sql-textarea"
          rows="18"
        />
        <pre v-else-if="ms.previewSql.value" class="sql-box">{{ ms.previewSql.value }}</pre>
        <p v-else class="muted">Bấm "Xem trước SQL", "Lưu" hoặc chọn 1 mô hình bên dưới để xem hoặc sửa mã SQL chuẩn dbt.</p>
      </template>
    </div>

    <div class="card">
      <h2 class="card-title">Mô hình đã tạo theo từng tầng ({{ ms.studio.models.length }})</h2>
      <div v-if="ms.studio.models.length === 0" class="muted">Chưa có tệp mô hình nào trong dự án.</div>
      <div v-else class="grouped-models">
        <div
          v-for="grp in [
            { key: 'staging', title: 'A. Staging (Làm sạch)', cls: 'badge-accent', items: ms.stagingModels.value },
            { key: 'dimension', title: 'B. Dimension (Danh mục)', cls: 'badge-success', items: ms.dimModels.value },
            { key: 'fact', title: 'C. Fact (Giao dịch)', cls: 'badge-warning', items: ms.factModels.value },
          ]"
          :key="grp.key"
          class="model-group"
        >
          <div class="group-label">
            <span>{{ grp.title }}</span>
            <span class="badge" :class="grp.cls">{{ grp.items.length }}</span>
          </div>
          <ul v-if="grp.items.length > 0" class="model-list">
            <li v-for="m in grp.items" :key="m.path" class="model-row">
              <button type="button" class="model-link" @click="ms.inspectExistingModel(m)">
                <strong>{{ m.name }}</strong>
                <span class="muted">{{ m.lines }} dòng</span>
              </button>
              <button type="button" class="btn btn-sm btn-danger" @click="ms.deleteExistingModel(m)">Xóa</button>
            </li>
          </ul>
          <p v-else class="muted" style="font-size: 12px">Chưa có bảng</p>
        </div>
      </div>
    </div>
  </div>
</template>
