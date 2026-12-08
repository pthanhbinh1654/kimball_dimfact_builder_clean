import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { connect as apiConnect, disconnect as apiDisconnect, connectionStatus, getDefaultConfig, fetchSchemas, updateOutputConfig as apiUpdateOutputConfig, getOutputConfig } from '@/api'

type Context = 'staging' | 'dimension' | 'fact'
type ContextSchemaConfig = { schema?: string; source_schema?: string }
type ConfigByContext = Record<Context, ContextSchemaConfig>

type ConnectionConfig = {
  schema?: string
  source_schema?: string
  dbtype?: string
  host?: string
  port?: number | string
  database?: string
  user?: string
  configs?: Partial<ConfigByContext>
  // allow backend to return additional fields without breaking TS
  [key: string]: unknown
}

export const useConnectionStore = defineStore('connection', () => {
  const connected = ref(false)
  const configInfo = ref<ConnectionConfig | null>(null)
  const configFiles = ref<{ name: string; path: string }[]>([])
  const schemas = ref<string[]>([])
  const loading = ref(false)
  const error = ref<string | null>(null)
  /** Đã kết nối DB — cho phép vào Staging/Dim/Fact/dbt-runner (schema cấu hình trên từng builder) */
  const workspaceReady = ref(false)

  // DBMS-aware computed properties
  const dbType = computed(() => configInfo.value?.dbtype || '')
  const isMySQL = computed(() => dbType.value === 'mysql')
  const isPostgreSQL = computed(() => dbType.value === 'postgres')
  const isSQLServer = computed(() => dbType.value === 'sqlserver')

  // Schema terminology based on DBMS
  const schemaTerm = computed(() => {
    if (isMySQL.value) return 'Database'
    if (isPostgreSQL.value) return 'Schema'
    if (isSQLServer.value) return 'Schema'
    return 'Schema'
  })

  const sourceSchemaTerm = computed(() => {
    if (isMySQL.value) return 'Database nguồn'
    if (isPostgreSQL.value) return 'Schema nguồn'
    if (isSQLServer.value) return 'Schema nguồn'
    return 'Schema nguồn'
  })

  const targetSchemaTerm = computed(() => {
    if (isMySQL.value) return 'Database đích'
    if (isPostgreSQL.value) return 'Schema đích'
    if (isSQLServer.value) return 'Schema đích'
    return 'Schema đích'
  })

  // Current schema values (global fallback)
  const currentSchema = computed(() => configInfo.value?.schema || '')
  const currentSourceSchema = computed(() => configInfo.value?.source_schema || '')

  // Per-context config (staging, dimension, fact)
  const configByContext = computed<Partial<ConfigByContext>>(() => configInfo.value?.configs ?? {})

  let statusInFlight: Promise<void> | null = null
  let lastStatusCheckedAt = 0

  async function checkStatus(force = false) {
    const now = Date.now()
    if (!force && statusInFlight) {
      return statusInFlight
    }
    if (!force && lastStatusCheckedAt > 0 && now - lastStatusCheckedAt < 1500) {
      return
    }
    statusInFlight = (async () => {
      try {
        const { data } = await connectionStatus()
        connected.value = data.connected
        configInfo.value = data.config ? { ...data.config, configs: (data.configs ?? {}) as Partial<ConfigByContext> } : null
        if (data.connected) {
          await loadSchemas()
          workspaceReady.value = true
        } else {
          workspaceReady.value = false
        }
        lastStatusCheckedAt = Date.now()
      } catch {
        connected.value = false
        workspaceReady.value = false
      } finally {
        statusInFlight = null
      }
    })()
    return statusInFlight
  }

  async function loadConfigFiles() {
    try {
      const { data } = await getDefaultConfig()
      configFiles.value = data.configs ?? []
    } catch {
      // ignore
    }
  }

  function filterUserSchemas(raw: string[]): string[] {
    return raw.filter((name) => {
      const n = (name || '').toLowerCase()
      if (!n) return false
      if (n === 'information_schema' || n === 'pg_catalog') return false
      if (n.startsWith('pg_')) return false
      return true
    })
  }

  async function loadSchemas() {
    try {
      const { data } = await fetchSchemas()
      const all = data.schemas ?? []
      schemas.value = filterUserSchemas(all)
    } catch {
      schemas.value = []
    }
  }

  async function connectFile(configPath: string) {
    loading.value = true
    error.value = null
    try {
      const { data } = await apiConnect({ config_file: configPath })
      connected.value = data.success
      configInfo.value = data.config ? { ...data.config, configs: (data.config.configs ?? {}) as Partial<ConfigByContext> } : null
      if (data.success) {
        workspaceReady.value = true
        await loadSchemas()
      }
    } catch (e: any) {
      error.value = e.response?.data?.error ?? e.message
      connected.value = false
      workspaceReady.value = false
    } finally {
      loading.value = false
    }
  }

  async function connectManual(payload: Record<string, unknown>) {
    loading.value = true
    error.value = null
    try {
      const { data } = await apiConnect(payload)
      connected.value = data.success
      configInfo.value = data.config ? { ...data.config, configs: (data.config.configs ?? {}) as Partial<ConfigByContext> } : null
      if (data.success) {
        workspaceReady.value = true
        await loadSchemas()
      }
    } catch (e: any) {
      error.value = e.response?.data?.error ?? e.message
      connected.value = false
      workspaceReady.value = false
    } finally {
      loading.value = false
    }
  }

  async function updateOutputConfig(schema: string, sourceSchema: string, context?: 'staging' | 'dimension' | 'fact') {
    try {
      const { data } = await apiUpdateOutputConfig(schema, sourceSchema, context)
      if (data.success) {
        const prev = configInfo.value ?? {}
        if (data.configs) {
          configInfo.value = { ...prev, configs: data.configs as Partial<ConfigByContext> }
        }
        if (data.config && !context) {
          configInfo.value = {
            ...prev,
            schema: data.config.schema ?? prev.schema ?? '',
            source_schema: data.config.source_schema ?? prev.source_schema ?? '',
          }
        } else if (data.config && context) {
          const configs: Partial<ConfigByContext> = { ...(prev.configs ?? {}), [context]: data.config as ContextSchemaConfig }
          configInfo.value = { ...prev, configs }
        }
      }
      return data
    } catch (e: any) {
      throw new Error(e.response?.data?.error ?? e.message)
    }
  }

  async function disconnectDb() {
    try {
      await apiDisconnect()
    } finally {
      connected.value = false
      configInfo.value = null
      schemas.value = []
      workspaceReady.value = false
      lastStatusCheckedAt = 0
    }
  }

  async function loadConfigForContext(context: 'staging' | 'dimension' | 'fact') {
    try {
      const { data } = await getOutputConfig(context)
      if (data.config) {
        const prev = configInfo.value ?? {}
        const configs: Partial<ConfigByContext> = { ...(prev.configs ?? {}), [context]: data.config as ContextSchemaConfig }
        configInfo.value = { ...prev, configs }
      }
      return data?.config
    } catch {
      return null
    }
  }

  return {
    connected, configInfo, configFiles, schemas, loading, error, workspaceReady,
    dbType, isMySQL, isPostgreSQL, isSQLServer,
    schemaTerm, sourceSchemaTerm, targetSchemaTerm,
    currentSchema, currentSourceSchema, configByContext,
    checkStatus, loadConfigFiles, loadSchemas, loadConfigForContext,
    connectFile, connectManual, updateOutputConfig, disconnectDb,
  }
})

