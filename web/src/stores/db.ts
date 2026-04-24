import { defineStore } from 'pinia'
import { ref } from 'vue'
import { fetchTables, fetchSchema } from '@/api'
import type { ColumnInfo } from '@/types'

export const useDbStore = defineStore('db', () => {
  const tables = ref<string[]>([])
  const dimTables = ref<string[]>([])
  const schemaCache = ref<Record<string, ColumnInfo[]>>({})
  const loading = ref(false)

  async function loadTables(context?: string) {
    loading.value = true
    try {
      const { data } = await fetchTables(context)
      tables.value = data.tables
    } catch {
      tables.value = []
    } finally {
      loading.value = false
    }
  }

  async function loadDimTables(context?: string) {
    try {
      const { data } = await fetchTables(context)
      dimTables.value = (data.tables ?? []).filter((t: string) => /^dim_/i.test(t))
    } catch {
      dimTables.value = []
    }
  }

  async function loadSchema(table: string, context?: string) {
    const cacheKey = context ? `${context}:${table}` : table
    if (schemaCache.value[cacheKey]) return schemaCache.value[cacheKey]
    try {
      const { data } = await fetchSchema(table, context)
      schemaCache.value[cacheKey] = data.columns
      return data.columns
    } catch {
      return []
    }
  }

  function clearSchemaCache() {
    schemaCache.value = {}
  }

  async function refreshAfterSchemaChange(context?: string) {
    clearSchemaCache()
    await Promise.all([loadTables(context), loadDimTables(context)])
  }

  return {
    tables,
    dimTables,
    schemaCache,
    loading,
    loadTables,
    loadDimTables,
    loadSchema,
    clearSchemaCache,
    refreshAfterSchemaChange,
  }
})
