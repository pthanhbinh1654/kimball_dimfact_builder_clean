import { defineStore } from 'pinia'
import { ref } from 'vue'
import { previewFact } from '@/api'
import type { FactConfig, FactPreview } from '@/types'

function emptyConfig(): FactConfig {
  return {
    name: '',
    source_tables: [],
    measure_columns: [],
    join_columns: [],
    join_conditions: [],
    grain: '',
    grain_columns: [],
    degenerate_dims: [],
    dimension_mappings: [],
    event_date_column: '',
    incremental: true,
    incremental_column: '_loaded_at',
    incremental_strategy: 'delete+insert',
    fact_type: 'transaction',
    measure_additivity: {},
    materialization: 'incremental',
    is_factless: false,
    is_late_arriving: false,
    hash_diff: false,
    snapshot_period: 'daily',
    snapshot_measures: [],
    milestone_dates: [],
    additional_columns: [],
    staging_latest_mode: 'use_latest_models',
    staging_snapshot_pipeline: true,
  }
}

export const useFactStore = defineStore('fact', () => {
  const config = ref<FactConfig>(emptyConfig())
  const preview = ref<FactPreview | null>(null)
  const loading = ref(false)
  const error = ref<string | null>(null)

  async function generate() {
    loading.value = true
    error.value = null
    try {
      // Dimension SK hiện lấy trực tiếp từ JOIN nguồn; luôn bỏ dimension_mappings.
      const payload: FactConfig = {
        ...config.value,
        dimension_mappings: [],
      }
      const { data } = await previewFact(payload)
      preview.value = data
    } catch (e: any) {
      error.value = e.response?.data?.error ?? e.message
    } finally {
      loading.value = false
    }
  }

  function reset() {
    config.value = emptyConfig()
    preview.value = null
    error.value = null
  }

  return { config, preview, loading, error, generate, reset }
})
