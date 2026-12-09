import { defineStore } from 'pinia'
import { ref } from 'vue'
import {
  modelsApi,
  sourcesApi,
  type ConnectionInfo,
  type DialectOption,
  type ModelSummary,
  type SavedProfile,
  type TableItem,
} from '@/api/v2'

export const useStudioStore = defineStore('studio', () => {
  const connected = ref(false)
  const connection = ref<ConnectionInfo | null>(null)
  const dialects = ref<DialectOption[]>([])
  const savedProfiles = ref<SavedProfile[]>([])
  const schemas = ref<string[]>([])
  const activeSchema = ref('')
  const tables = ref<TableItem[]>([])
  const models = ref<ModelSummary[]>([])
  const initialized = ref(false)

  async function refreshStatus() {
    const { data } = await sourcesApi.status()
    connected.value = data.connected
    connection.value = data.connection
    dialects.value = data.dialects
    savedProfiles.value = data.saved_profiles
    if (data.connected && data.connection) {
      activeSchema.value = activeSchema.value || data.connection.source_schema
      await Promise.all([refreshSchemas(), refreshModels()])
    } else {
      schemas.value = []
      tables.value = []
      await refreshModels()
    }
    initialized.value = true
  }

  async function refreshSchemas() {
    if (!connected.value) return
    const { data } = await sourcesApi.schemas()
    schemas.value = data.schemas
    if (!activeSchema.value || !schemas.value.includes(activeSchema.value)) {
      activeSchema.value = connection.value?.source_schema || schemas.value[0] || ''
    }
    if (activeSchema.value) {
      await loadTables(activeSchema.value)
    }
  }

  async function loadTables(schema: string) {
    if (!connected.value || !schema) return
    tables.value = []
    const { data } = await sourcesApi.tables(schema)
    activeSchema.value = schema
    tables.value = data.tables
  }

  async function refreshModels() {
    const { data } = await modelsApi.list()
    models.value = data.models
  }

  async function setConnected(conn: ConnectionInfo, schemaList: string[]) {
    connected.value = true
    connection.value = conn
    schemas.value = schemaList
    activeSchema.value = conn.source_schema || schemaList[0] || ''
    if (activeSchema.value) {
      await loadTables(activeSchema.value)
    }
    await refreshModels()
  }

  async function disconnect() {
    await sourcesApi.disconnect()
    connected.value = false
    connection.value = null
    schemas.value = []
    tables.value = []
    activeSchema.value = ''
  }

  return {
    connected,
    connection,
    dialects,
    savedProfiles,
    schemas,
    activeSchema,
    tables,
    models,
    initialized,
    refreshStatus,
    refreshSchemas,
    loadTables,
    refreshModels,
    setConnected,
    disconnect,
  }
})
