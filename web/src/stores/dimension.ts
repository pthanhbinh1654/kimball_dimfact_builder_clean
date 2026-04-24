import { defineStore } from 'pinia'
import { ref } from 'vue'
import { previewDimension, previewDateDimension } from '@/api'
import type { DimensionConfig, DimensionPreview } from '@/types'

type DimensionMode = 'standard' | 'date'

function emptyConfig(): DimensionConfig {
  return {
    name: '',
    source_tables: [],
    selected_columns: [],
    join_columns: [],
    join_conditions: [],
    hash_columns: [],
    scd_type: 2,
    natural_key: '',
    natural_keys: [],
    change_timestamp_column: '',
    // SCD2 default: incremental (giữ lịch sử + merge)
    materialization: 'incremental',
    scd0_columns: [],
    scd3_columns: [],
    audit_columns: false,
    surrogate_key_strategy: 'hash',
    date_start_year: 2020,
    date_end_year: 2030,
    date_locale: 'vi',
  }
}

export const useDimensionStore = defineStore('dimension', () => {
  const config = ref<DimensionConfig>(emptyConfig())
  const preview = ref<DimensionPreview | null>(null)
  const loading = ref(false)
  const error = ref<string | null>(null)

  function normalizePreview(data: any): DimensionPreview {
    return {
      success: Boolean(data?.success ?? true),
      sql: String(data?.sql ?? ''),
      column_count: Number(data?.column_count ?? 0),
      validation: Array.isArray(data?.validation) ? data.validation : [],
      blocked: Boolean(data?.blocked ?? false),
    }
  }

  async function generate(mode: DimensionMode = 'standard') {
    loading.value = true
    error.value = null
    try {
      if (mode === 'date') {
        const startYear = Number(config.value.date_start_year || 2020)
        const endYear = Number(config.value.date_end_year || 2030)
        const { data } = await previewDateDimension({
          name: config.value.name,
          start_date: `${startYear}-01-01`,
          end_date: `${endYear}-12-31`,
          locale: config.value.date_locale || 'vi',
          materialization: config.value.materialization,
          audit_columns: config.value.audit_columns,
        })
        preview.value = normalizePreview(data)
      } else {
        const { data } = await previewDimension(config.value)
        preview.value = normalizePreview(data)
      }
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
