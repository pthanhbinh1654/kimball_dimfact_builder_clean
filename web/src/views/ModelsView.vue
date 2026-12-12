<script setup lang="ts">
import { useRouter } from 'vue-router'
import DimensionTabForm from '@/components/models/DimensionTabForm.vue'
import FactTabForm from '@/components/models/FactTabForm.vue'
import ModelsRightPanel from '@/components/models/ModelsRightPanel.vue'
import StagingTabForm from '@/components/models/StagingTabForm.vue'
import { useModelsState } from '@/composables/useModelsState'
import '@/styles/models-shared.css'

const router = useRouter()
const ms = useModelsState()
</script>

<template>
  <section class="models-page">
    <div class="page-head">
      <div>
        <h1>2. Thiết kế Mô hình</h1>
        <p class="muted">
          Tạo lần lượt theo chuẩn ngành: <strong>Staging (Làm sạch)</strong> → <strong>Dimension (Danh mục)</strong> → <strong>Fact (Giao dịch)</strong>.
        </p>
      </div>
      <div class="row-actions">
        <button
          type="button"
          class="btn btn-primary"
          :disabled="ms.studio.models.length === 0"
          @click="router.push('/run')"
        >
          Tiếp tục: Chạy &amp; Kiểm tra →
        </button>
      </div>
    </div>

    <div v-if="!ms.studio.connected" class="alert alert-info">
      Chưa kết nối cơ sở dữ liệu nguồn. Vào <RouterLink to="/sources">Bước 1: Nguồn dữ liệu</RouterLink> để kết nối trước.
    </div>
    <div v-if="ms.errorMsg.value" class="alert alert-error" role="alert">{{ ms.errorMsg.value }}</div>
    <div v-if="ms.successMsg.value" class="alert alert-success">{{ ms.successMsg.value }}</div>

    <div class="pipeline-flow" role="tablist" aria-label="Dòng chảy tạo mô hình">
      <RouterLink to="/sources" class="flow-card flow-source">
        <span class="flow-step">Nguồn gốc</span>
        <strong>{{ ms.studio.tables.length }} bảng DB</strong>
        <small class="muted">{{ ms.studio.activeSchema || 'Chưa chọn' }}</small>
      </RouterLink>
      <span class="flow-arrow" aria-hidden="true">→</span>

      <button
        type="button"
        role="tab"
        class="flow-card flow-staging"
        :aria-selected="ms.activeTab.value === 'staging'"
        :class="{ active: ms.activeTab.value === 'staging', done: ms.stagingModels.value.length > 0 }"
        @click="ms.activeTab.value = 'staging'"
      >
        <span class="flow-step">A. Làm sạch (Staging)</span>
        <strong>{{ ms.stagingModels.value.length }} bảng</strong>
        <small class="muted">Chuẩn hóa 1-1</small>
      </button>
      <span class="flow-arrow" aria-hidden="true">→</span>

      <button
        type="button"
        role="tab"
        class="flow-card flow-dim"
        :aria-selected="ms.activeTab.value === 'dimension'"
        :class="{ active: ms.activeTab.value === 'dimension', done: ms.dimModels.value.length > 0 }"
        @click="ms.activeTab.value = 'dimension'"
      >
        <span class="flow-step">B. Danh mục (Dimension)</span>
        <strong>{{ ms.dimModels.value.length }} bảng</strong>
        <small class="muted">Khách hàng, Sản phẩm, Ngày</small>
      </button>
      <span class="flow-arrow" aria-hidden="true">→</span>

      <button
        type="button"
        role="tab"
        class="flow-card flow-fact"
        :aria-selected="ms.activeTab.value === 'fact'"
        :class="{ active: ms.activeTab.value === 'fact', done: ms.factModels.value.length > 0 }"
        @click="ms.activeTab.value = 'fact'"
      >
        <span class="flow-step">C. Giao dịch (Fact)</span>
        <strong>{{ ms.factModels.value.length }} bảng</strong>
        <small class="muted">Nối Dim + Số liệu</small>
      </button>
    </div>

    <div class="workspace-grid">
      <div class="card">
        <StagingTabForm v-if="ms.activeTab.value === 'staging'" :ms="ms" />
        <DimensionTabForm v-else-if="ms.activeTab.value === 'dimension'" :ms="ms" />
        <FactTabForm v-else :ms="ms" />
      </div>
      <ModelsRightPanel :ms="ms" />
    </div>
  </section>
</template>
