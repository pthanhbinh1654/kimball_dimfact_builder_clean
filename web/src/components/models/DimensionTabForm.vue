<script setup lang="ts">
import HelpTip from '@/components/HelpTip.vue'
import MultiJoinEditor from '@/components/MultiJoinEditor.vue'
import type { ModelsState } from '@/composables/useModelsState'

const { ms } = defineProps<{ ms: ModelsState }>()
</script>

<template>
  <div>
    <div class="dim-head">
      <h2 class="card-title" style="margin-bottom: 0">
        Tạo bảng Danh mục (Dimension)
        <HelpTip
          text="Dimension lưu thông tin mô tả đối tượng để lọc và nhóm báo cáo (Khách hàng, Sản phẩm, Thời gian). Tự tạo khóa kỹ thuật (Surrogate Key)."
          example="VD: dim_customers, dim_products, dim_date"
        />
      </h2>
      <button type="button" class="btn btn-sm" :disabled="ms.busy.value" @click="ms.handleCreateDimDate">
        + Tạo nhanh dim_date
      </button>
    </div>

    <p v-if="ms.stagingModels.value.length === 0" class="alert alert-info" style="margin-top: 12px">
      Hãy tạo bảng Staging ở Tab A trước để làm đầu vào cho Dimension.
    </p>

    <div v-else style="margin-top: 12px">
      <div class="field">
        <label for="dim-stg">1. Bảng Staging nguồn</label>
        <select id="dim-stg" v-model="ms.dimStaging.value" name="dim_staging">
          <option value="">-- Chọn bảng Staging --</option>
          <option v-for="m in ms.stagingModels.value" :key="m.name" :value="m.name">{{ m.name }}</option>
        </select>
      </div>

      <div class="grid-2">
        <div class="field">
          <label for="dim-name">2. Tên bảng Dimension</label>
          <input
            id="dim-name"
            v-model="ms.dimName.value"
            name="dim_name"
            type="text"
            placeholder="dim_customers"
            @blur="ms.normalizeModelInput('dim')"
          />
        </div>
        <div class="field">
          <div class="field-top">
            <label for="dim-bk">
              3. Khóa nghiệp vụ (Business Key)
              <HelpTip text="Cột định danh duy nhất của đối tượng trong hệ thống gốc. Có thể ghép nhiều cột nếu không có 1 ID đơn." example="VD: customer_id hoặc currency_code + rate_date" />
            </label>
            <button
              v-if="ms.dimBaseCols.value.length > 1"
              type="button"
              class="btn-link"
              @click="ms.showDimCombo.value = !ms.showDimCombo.value"
            >
              {{ ms.showDimCombo.value ? 'Thu gọn' : '+ Ghép khóa' }}
            </button>
          </div>
          <select id="dim-bk" v-model="ms.dimBk.value" name="dim_bk">
            <option value="">-- Chọn cột khóa --</option>
            <option v-for="c in ms.dimBaseCols.value" :key="c" :value="c">{{ c }}</option>
          </select>
          <div v-if="ms.dimAllBks.value.length > 1" class="combo-summary">
            Khóa ghép: <code>{{ ms.dimAllBks.value.join(' + ') }}</code>
          </div>
          <div v-if="ms.showDimCombo.value && ms.dimBaseCols.value.length > 1" class="combo-picker">
            <span class="muted">Chọn thêm cột ghép vào khóa nghiệp vụ:</span>
            <div class="chip-grid">
              <label v-for="c in ms.dimBaseCols.value.filter((x) => x !== ms.dimBk.value)" :key="`ebk-${c}`" :for="`dim-ebk-${c}`" class="chip-check">
                <input :id="`dim-ebk-${c}`" v-model="ms.dimExtraBks.value" :name="`dim_ebk_${c}`" type="checkbox" :value="c" />
                <span>{{ c }}</span>
              </label>
            </div>
          </div>
        </div>
      </div>

      <div class="field">
        <span class="field-heading">4. Cột thuộc tính giữ lại ({{ ms.dimAttrs.value.filter((c) => !ms.dimAllBks.value.includes(c)).length }})</span>
        <div v-if="ms.dimBaseCols.value.length > 0" class="chip-grid">
          <label v-for="c in ms.dimBaseCols.value.filter((x) => !ms.dimAllBks.value.includes(x))" :key="c" :for="`dim-attr-${c}`" class="chip-check">
            <input :id="`dim-attr-${c}`" v-model="ms.dimAttrs.value" :name="`dim_attr_${c}`" type="checkbox" :value="c" />
            <span>{{ c }}</span>
          </label>
        </div>
        <p v-else class="muted">Chọn bảng Staging ở bước 1 để hiện danh sách cột thuộc tính.</p>
      </div>

      <details class="advanced-box">
        <summary>Nâng cao: SCD Type 2 (lưu lịch sử), nối nhiều bảng phụ &amp; Unknown (-1)</summary>
        <div class="scd-box">
          <label for="dim-opt-scd2" class="toggle-line">
            <input id="dim-opt-scd2" v-model="ms.dimScd2.value" name="dim_scd2" type="checkbox" />
            <span><strong>Lưu lịch sử thay đổi (SCD Type 2)</strong> bằng <code>dbt snapshot</code> chuẩn ngành</span>
          </label>
          <div v-if="ms.dimScd2.value" class="grid-2" style="margin-top: 8px">
            <div class="field">
              <label for="dim-scd-strat">Chiến lược phát hiện đổi</label>
              <select id="dim-scd-strat" v-model="ms.dimScdStrategy.value" name="dim_scd_strategy">
                <option value="timestamp">Theo cột ngày cập nhật (Khuyên dùng)</option>
                <option value="check">So sánh thay đổi các cột</option>
              </select>
            </div>
            <div v-if="ms.dimScdStrategy.value === 'timestamp'" class="field">
              <label for="dim-scd-upd">Cột ngày cập nhật (updated_at)</label>
              <select id="dim-scd-upd" v-model="ms.dimScdUpdatedAt.value" name="dim_scd_updated_at">
                <option value="">-- Chọn cột --</option>
                <option v-for="c in ms.dimBaseCols.value" :key="c" :value="c">{{ c }}</option>
              </select>
            </div>
          </div>
        </div>
        <MultiJoinEditor
          v-model:joins="ms.dimJoins.value"
          :base-model="ms.dimStaging.value"
          :base-cols="ms.dimBaseCols.value"
          :staging-models="ms.stagingModels.value"
          :show-attributes="true"
          id-prefix="dim"
        />
        <label for="dim-opt-unk" class="toggle-line">
          <input id="dim-opt-unk" v-model="ms.dimUnknownRow.value" name="dim_unknown_row" type="checkbox" />
          <span>Thêm dòng mặc định <code>Unknown (-1)</code> để khớp các dòng Fact mồ côi</span>
        </label>
      </details>

      <div class="row-actions">
        <button type="button" class="btn" :disabled="!ms.dimStaging.value || !ms.dimBk.value || ms.busy.value" @click="ms.handleDimAction(false)">
          Xem trước SQL
        </button>
        <button type="button" class="btn btn-primary" :disabled="!ms.dimStaging.value || !ms.dimBk.value || ms.busy.value" @click="ms.handleDimAction(true)">
          Lưu Dimension
        </button>
      </div>
    </div>
  </div>
</template>
