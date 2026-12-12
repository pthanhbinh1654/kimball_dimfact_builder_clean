<script setup lang="ts">
import FactLookupEditor from '@/components/FactLookupEditor.vue'
import HelpTip from '@/components/HelpTip.vue'
import MultiJoinEditor from '@/components/MultiJoinEditor.vue'
import UnionFactBuilder from '@/components/UnionFactBuilder.vue'
import type { ModelsState } from '@/composables/useModelsState'

const { ms } = defineProps<{ ms: ModelsState }>()
</script>

<template>
  <div>
    <div class="dim-head" style="margin-bottom: 10px">
      <h2 class="card-title" style="margin-bottom: 0">
        Tạo bảng Giao dịch / Chỉ số (Fact)
        <HelpTip
          text="Fact lưu các sự kiện và con số đo lường (doanh thu, số lượng), nối sang các bảng Dimension qua khóa kỹ thuật."
          example="VD: fct_order_items nối sang dim_products và dim_customers"
        />
      </h2>
      <div v-if="ms.stagingModels.value.length >= 2" class="preview-tabs" role="tablist" aria-label="Chế độ tạo Fact">
        <button
          type="button"
          role="tab"
          class="ptab"
          :aria-selected="ms.fctMode.value === 'standard'"
          :class="{ active: ms.fctMode.value === 'standard' }"
          @click="ms.fctMode.value = 'standard'"
        >
          1 nguồn chính
        </button>
        <button
          type="button"
          role="tab"
          class="ptab"
          :aria-selected="ms.fctMode.value === 'union'"
          :class="{ active: ms.fctMode.value === 'union' }"
          @click="ms.fctMode.value = 'union'"
        >
          Gộp nhiều nguồn (UNION ALL)
        </button>
      </div>
    </div>

    <p v-if="ms.stagingModels.value.length === 0" class="alert alert-info">
      Hãy tạo bảng Staging ở Tab A trước để làm đầu vào cho Fact.
    </p>

    <UnionFactBuilder
      v-else-if="ms.fctMode.value === 'union'"
      :staging-models="ms.stagingModels.value"
      :dim-models="ms.dimModels.value"
      :busy="ms.busy.value"
      @preview="(p) => ms.handleUnionFactAction(false, p)"
      @save="(p) => ms.handleUnionFactAction(true, p)"
    />

    <div v-else>
      <div class="field">
        <label for="fct-stg">1. Bảng Staging giao dịch chính</label>
        <select id="fct-stg" v-model="ms.fctStaging.value" name="fct_staging">
          <option value="">-- Chọn bảng Staging --</option>
          <option v-for="m in ms.stagingModels.value" :key="m.name" :value="m.name">{{ m.name }}</option>
        </select>
      </div>

      <div class="grid-2">
        <div class="field">
          <label for="fct-name">2. Tên bảng Fact</label>
          <input
            id="fct-name"
            v-model="ms.fctName.value"
            name="fct_name"
            type="text"
            placeholder="fct_order_items"
            @blur="ms.normalizeModelInput('fct')"
          />
        </div>
        <div class="field">
          <div class="field-top">
            <label for="fct-grain">
              3. Khóa định danh dòng (Grain)
              <HelpTip
                text="Mỗi dòng trong bảng Fact đại diện cho 1 đơn vị sự kiện nào? Nếu cần ghép nhiều cột (Composite Grain), bấm '+ Ghép cột'."
                example="VD: order_item_id hoặc ma_hop_dong + line_seq"
              />
            </label>
            <button
              v-if="ms.fctBaseCols.value.length > 1"
              type="button"
              class="btn-link"
              @click="ms.showFctCombo.value = !ms.showFctCombo.value"
            >
              {{ ms.showFctCombo.value ? 'Thu gọn' : '+ Ghép cột' }}
            </button>
          </div>
          <select id="fct-grain" v-model="ms.fctGrain.value" name="fct_grain">
            <option value="">-- Chọn cột Grain --</option>
            <option v-for="c in ms.fctBaseCols.value" :key="c" :value="c">{{ c }}</option>
          </select>
          <div v-if="ms.fctAllGrains.value.length > 1" class="combo-summary">
            Grain ghép: <code>{{ ms.fctAllGrains.value.join(' + ') }}</code>
          </div>
          <div v-if="ms.showFctCombo.value && ms.fctBaseCols.value.length > 1" class="combo-picker">
            <span class="muted">Chọn thêm cột ghép vào Grain (Composite Grain):</span>
            <div class="chip-grid">
              <label v-for="c in ms.fctBaseCols.value.filter((x) => x !== ms.fctGrain.value)" :key="`egr-${c}`" :for="`fct-egr-${c}`" class="chip-check">
                <input :id="`fct-egr-${c}`" v-model="ms.fctExtraGrains.value" :name="`fct_egr_${c}`" type="checkbox" :value="c" />
                <span>{{ c }}</span>
              </label>
            </div>
          </div>
        </div>
      </div>

      <div class="field">
        <span class="field-heading">4. Cột số liệu đo lường (Measures: {{ ms.fctMeasures.value.filter((c) => !ms.fctAllGrains.value.includes(c)).length }})</span>
        <div v-if="ms.fctBaseCols.value.length > 0" class="chip-grid">
          <label v-for="c in ms.fctBaseCols.value.filter((x) => !ms.fctAllGrains.value.includes(x))" :key="c" :for="`fct-m-${c}`" class="chip-check">
            <input :id="`fct-m-${c}`" v-model="ms.fctMeasures.value" :name="`fct_m_${c}`" type="checkbox" :value="c" />
            <span>{{ c }}</span>
          </label>
        </div>
        <p v-else class="muted">Chọn bảng Staging ở bước 1 để hiện danh sách cột số liệu.</p>
        <label for="fct-opt-factless" class="toggle-line" style="margin-top: 6px">
          <input id="fct-opt-factless" v-model="ms.fctIsFactless.value" name="fct_is_factless" type="checkbox" />
          <span>Bảng sự kiện không số đo (Factless — tự thêm cột <code>event_count = 1</code>)</span>
        </label>
      </div>

      <div class="field">
        <div class="dim-head">
          <span class="field-heading">5. Nối sang bảng Dimension ({{ ms.fctLookups.value.length }})</span>
          <div class="row-actions">
            <button type="button" class="btn btn-sm" :disabled="!ms.fctStaging.value" @click="ms.refreshSuggestedJoins">
              ✨ Tự gợi ý nối Dim
            </button>
            <button type="button" class="btn btn-sm" :disabled="ms.dimModels.value.length === 0" @click="ms.addManualLookup">
              + Thêm nối
            </button>
          </div>
        </div>
        <FactLookupEditor
          v-model:lookups="ms.fctLookups.value"
          :dim-models="ms.dimModels.value"
          :base-cols="ms.fctBaseCols.value"
          :staging-models="ms.stagingModels.value"
          :sec-joins="ms.fctJoins.value"
        />
      </div>

      <details class="advanced-box">
        <summary>Nâng cao: Nạp tăng dần (Incremental), nối Staging phụ, Orphan (-1) &amp; WHERE</summary>
        <div class="scd-box">
          <label for="fct-opt-incr" class="toggle-line">
            <input id="fct-opt-incr" v-model="ms.fctIncremental.value" name="fct_incremental" type="checkbox" />
            <span><strong>Nạp tăng dần an toàn (Incremental)</strong> theo <code>updated_at</code> (chống lọt giao dịch đến trễ)</span>
          </label>
          <div v-if="ms.fctIncremental.value" class="field" style="margin-top: 8px">
            <label for="fct-incr-col">Cột mốc tăng dần (chọn updated_at / _loaded_at — KHÔNG chọn event_date)</label>
            <select id="fct-incr-col" v-model="ms.fctIncrCol.value" name="fct_incr_col">
              <option value="">-- Chọn cột watermark --</option>
              <option v-for="c in ms.fctBaseCols.value" :key="c" :value="c">{{ c }}</option>
            </select>
          </div>
        </div>
        <label for="fct-opt-orphan" class="toggle-line" style="margin-bottom: 10px">
          <input id="fct-opt-orphan" v-model="ms.fctCoalesceUnknown.value" name="fct_coalesce_unknown" type="checkbox" />
          <span>Bảo toàn dòng thiếu khóa Dimension (<code>COALESCE(sk, '-1')</code>, không làm rơi giao dịch)</span>
        </label>
        <MultiJoinEditor
          v-model:joins="ms.fctJoins.value"
          :base-model="ms.fctStaging.value"
          :base-cols="ms.fctBaseCols.value"
          :staging-models="ms.stagingModels.value"
          :show-attributes="true"
          id-prefix="fct"
        />
        <div class="grid-2">
          <div class="field">
            <label for="fct-ed">Cột ngày sự kiện</label>
            <select id="fct-ed" v-model="ms.fctEventDate.value" name="fct_event_date">
              <option value="">Không chọn</option>
              <option v-for="c in (ms.fctEventDateSource.value === 'sec' ? ms.fctFirstJoinCols.value : ms.fctBaseCols.value)" :key="c" :value="c">
                {{ c }}
              </option>
            </select>
          </div>
          <div v-if="ms.fctJoins.value.length > 0" class="field">
            <label for="fct-ed-src">Nguồn cột ngày</label>
            <select id="fct-ed-src" v-model="ms.fctEventDateSource.value" name="fct_event_date_src">
              <option value="base">Từ bảng chính</option>
              <option value="sec">Từ bảng phụ #1</option>
            </select>
          </div>
        </div>
        <div class="field">
          <label for="fct-where">Điều kiện lọc WHERE (tùy chọn)</label>
          <input id="fct-where" v-model="ms.fctWhere.value" name="fct_where" type="text" placeholder="VD: base.quantity > 0" />
        </div>
      </details>

      <div class="row-actions">
        <button
          type="button"
          class="btn"
          :disabled="!ms.fctStaging.value || !ms.fctGrain.value || (!ms.fctIsFactless.value && ms.fctMeasures.value.length === 0) || ms.busy.value"
          @click="ms.handleFactAction(false)"
        >
          Xem trước SQL
        </button>
        <button
          type="button"
          class="btn btn-primary"
          :disabled="!ms.fctStaging.value || !ms.fctGrain.value || (!ms.fctIsFactless.value && ms.fctMeasures.value.length === 0) || ms.busy.value"
          @click="ms.handleFactAction(true)"
        >
          Lưu Fact
        </button>
      </div>
    </div>
  </div>
</template>
