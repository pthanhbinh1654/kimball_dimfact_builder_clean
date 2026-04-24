import { defineStore } from 'pinia'
import { ref } from 'vue'
import { previewStaging } from '@/api'
import type { StagingConfig, StagingPreview } from '@/types'

export const useStagingStore = defineStore('staging', () => {
  const config = ref<StagingConfig>({
    table_name: '',
    pk_columns: [],
    fk_columns: [],
    exclude_columns: [],
    rename_map: {},
    exclude_system_cols: true,
    cdc_soft_delete: true,
    materialization: 'incremental',
    business_rules: [],
    grain_columns: [],
  })
  const preview = ref<StagingPreview | null>(null)
  const previews = ref<Record<string, StagingPreview>>({})
  const batchErrors = ref<Record<string, string>>({})
  const loading = ref(false)
  const error = ref<string | null>(null)

  async function generate() {
    loading.value = true
    error.value = null
    batchErrors.value = {}
    try {
      const { data } = await previewStaging(config.value)
      preview.value = data
      const cfgTable = (config.value.table_name || '').trim()
      const apiTable = (data.table != null ? String(data.table) : '').trim()
      previews.value = {
        ...(cfgTable ? { [cfgTable]: data } : {}),
        ...(apiTable && apiTable !== cfgTable ? { [apiTable]: data } : {}),
      }
      if (!Object.keys(previews.value).length && apiTable) {
        previews.value = { [apiTable]: data }
      }
    } catch (e: any) {
      error.value = e.response?.data?.error ?? e.message
      previews.value = {}
    } finally {
      loading.value = false
    }
  }

  async function generateBatch(configs: StagingConfig[]) {
    loading.value = true
    error.value = null
    preview.value = null
    previews.value = {}
    batchErrors.value = {}

    const validConfigs = (configs || []).filter((cfg) => (cfg.table_name || '').trim())
    if (!validConfigs.length) {
      error.value = 'Phải chọn ít nhất 1 bảng nguồn hợp lệ'
      loading.value = false
      return
    }

    // Gọi tuần tự để tránh dùng chung kết nối DB / config khiến lỗi "no results to fetch"
    for (const cfg of validConfigs) {
      const table = (cfg.table_name || '').trim()
      try {
        const { data } = await previewStaging(cfg)
        previews.value[table] = data
      } catch (e: any) {
        batchErrors.value[table] = e.response?.data?.error ?? e.message ?? 'Unknown error'
      }
    }

    for (const cfg of validConfigs) {
      const table = (cfg.table_name || '').trim()
      if (table && previews.value[table]) {
        preview.value = previews.value[table]
        break
      }
    }

    if (!preview.value) {
      error.value = 'Không thể sinh SQL cho các bảng đã chọn'
    }

    loading.value = false
  }

  function reset() {
    config.value = {
      table_name: '',
      pk_columns: [],
      fk_columns: [],
      exclude_columns: [],
      rename_map: {},
      exclude_system_cols: true,
      cdc_soft_delete: true,
      materialization: 'incremental',
      business_rules: [],
      grain_columns: [],
    }
    preview.value = null
    previews.value = {}
    batchErrors.value = {}
    error.value = null
  }

  return {
    config,
    preview,
    previews,
    batchErrors,
    loading,
    error,
    generate,
    generateBatch,
    reset,
  }
})
