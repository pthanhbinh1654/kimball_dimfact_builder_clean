import api from './client'
import type {
  ColumnInfo,
  StagingConfig,
  StagingPreview,
  DimensionConfig,
  DimensionPreview,
  FactConfig,
  FactPreview,
  PipelineRunRequest,
  PipelineRunResult,
  PipelineLog,
  DbtCommandResponse,
  DbtCompileResponse,
  DashboardData,
  ModelGraphData,
  ModelImpactData,
  ColumnLineageData,
  SemanticMetric,
  SemanticRegistryData,
  MetadataResponse,
  MetadataRefreshResponse,
  DataDictionaryResponse,
  DocsGenerateResponse,
  ModelFilesResponse,
} from '@/types'

// ---- DB ----
export const testConnection = () =>
  api.get<{ status: string; message: string }>('/connection/status')

export const fetchTables = (context?: string) =>
  api.get<{ tables: string[] }>('/tables', context ? { params: { context } } : {})

export const fetchTablesWithTarget = (context?: string) =>
  api.get<{ tables: string[] }>('/tables', { params: { include_target: 1, ...(context ? { context } : {}) } })

export const fetchSchema = (table: string, context?: string) =>
  api.get<{ columns: ColumnInfo[] }>(`/tables/${encodeURIComponent(table)}/columns`, context ? { params: { context } } : {})

export const fetchSchemas = () =>
  api.get<{ success: boolean; schemas: string[] }>('/schemas')

export const updateOutputConfig = (schema: string, source_schema: string, context?: 'staging' | 'dimension' | 'fact') =>
  api.patch<{ success: boolean; config: Record<string, string>; configs?: Record<string, Record<string, string>>; table_count?: number }>(
    '/connection/output-config', { schema, source_schema, context }
  )

export const getOutputConfig = (context?: 'staging' | 'dimension' | 'fact') =>
  api.get<{ config?: Record<string, string>; configs?: Record<string, Record<string, string>> }>(
    '/connection/output-config', context ? { params: { context } } : {}
  )

// ---- Connection ----
export const connect = (payload: Record<string, unknown>) =>
  api.post('/connect', payload)

export const disconnect = () =>
  api.post('/disconnect')

export const connectionStatus = () =>
  api.get('/connection/status')

export const getDefaultConfig = () =>
  api.get('/config/default')

/** Xác thực user/password và lấy danh sách database (không giữ kết nối toàn cục). */
export const listDatabases = (payload: Record<string, unknown>) =>
  api.post<{ success: boolean; databases?: string[]; error?: string }>('/db/list-databases', payload)

// ---- Table detail ----
export const fetchTablePK = (table: string, context?: string) =>
  api.get<{ pk_columns: string[] }>(`/tables/${encodeURIComponent(table)}/pk`, context ? { params: { context } } : {})

export const fetchTableFK = (table: string, context?: string) =>
  api.get<{ fk_columns: string[] }>(`/tables/${encodeURIComponent(table)}/fk`, context ? { params: { context } } : {})

export const fetchSystemColumns = (table: string, context?: string) =>
  api.get<{ system_columns: string[] }>(`/tables/${encodeURIComponent(table)}/system-columns`, context ? { params: { context } } : {})

export const fetchCommonColumns = (tables: string[]) =>
  api.post<{ common_columns: string[] }>('/common-columns', { tables })

/** Gợi ý grain từ DB (độ phân biệt COUNT DISTINCT) — một bảng staging. */
export const fetchGrainSuggestions = (table: string, context?: string) =>
  api.get<{
    success: boolean
    table: string
    single: Array<{ columns: string[]; uniqueness_ratio: number }>
    composite: Array<{ columns: string[]; uniqueness_ratio: number }>
    row_count: number
  }>('/suggestions/grain', { params: context ? { table, context } : { table } })

// ---- Staging ----
export const previewStaging = (config: StagingConfig) =>
  api.post<StagingPreview>('/staging/preview', config)

// ---- Dimension ----
export const previewDimension = (config: DimensionConfig) =>
  api.post<DimensionPreview>('/dimension/preview', config)

export const previewDateDimension = (config: Record<string, unknown>) =>
  api.post('/dimension/date/preview', config)

export const previewJunkDimension = (config: Record<string, unknown>) =>
  api.post('/dimension/junk/preview', config)

// ---- Fact ----
export const previewFact = (config: FactConfig) =>
  api.post<FactPreview>('/fact/preview', config)

export const previewFactSnapshot = (config: Record<string, unknown>) =>
  api.post('/fact/snapshot/preview', config)

// ---- Pipeline ----
export const runPipeline = (req: PipelineRunRequest) =>
  api.post<PipelineRunResult>('/pipeline/run', req)

export const fetchPipelineLogs = (runId: string) =>
  api.get<PipelineLog>(`/pipeline/logs/${encodeURIComponent(runId)}`)

export const rerunFailedPipeline = (runId: string) =>
  api.post<PipelineRunResult>(`/pipeline/rerun-failed/${encodeURIComponent(runId)}`)

const DBT_TIMEOUT_MS = 300_000 // 5 phút (staging lớn có thể chạy lâu)

export const dbtRun = (payload: Record<string, unknown>) =>
  api.post('/dbt/run', payload, { timeout: DBT_TIMEOUT_MS })

export const dbtTest = (payload: Record<string, unknown>) =>
  api.post<DbtCommandResponse>('/dbt/test', payload, { timeout: DBT_TIMEOUT_MS })

export const dbtCompile = (payload: Record<string, unknown>) =>
  api.post<DbtCompileResponse>('/dbt/compile', payload, { timeout: DBT_TIMEOUT_MS })

export const dbtWriteAndRun = (payload: Record<string, unknown>) =>
  api.post('/dbt/write-and-run', payload, { timeout: DBT_TIMEOUT_MS })

export const fetchExecutionFiles = () =>
  api.get('/execution/files')

export const fetchDbtExistingFiles = () =>
  api.get<{
    success: boolean
    staging: Array<{ filename: string; path: string; model_name: string; topic: 'staging' | 'dimension' | 'fact' }>
    dimension: Array<{ filename: string; path: string; model_name: string; topic: 'staging' | 'dimension' | 'fact' }>
    fact: Array<{ filename: string; path: string; model_name: string; topic: 'staging' | 'dimension' | 'fact' }>
  }>('/dbt/existing-files')

export const dbtRunSql = (payload: {
  sql_text: string
  input_schema?: string
  output_schema?: string
  target_name?: string
  /** safe: hậu tố ngẫu nhiên khi trùng model; overwrite: cùng tên bảng; append: hậu tố cố định __adhoc_paste */
  relation_mode?: 'safe' | 'overwrite' | 'append'
}) => api.post('/dbt/run-sql', payload, { timeout: DBT_TIMEOUT_MS })

// ---- Test Lab ----
export const testLabWatermarkDebug = (params?: { pipeline_name?: string; limit?: number }) =>
  api.get('/test-lab/watermark-debug', { params: params ?? {} })

export const testLabReplayRange = (payload: Record<string, unknown>) =>
  api.post('/test-lab/replay-range', payload, { timeout: DBT_TIMEOUT_MS })

export const testLabStateDiff = (payload: Record<string, unknown>) =>
  api.post('/test-lab/state-diff', payload, { timeout: DBT_TIMEOUT_MS })

export const testLabIdempotencyCheck = (payload: Record<string, unknown>) =>
  api.post('/test-lab/idempotency-check', payload, { timeout: DBT_TIMEOUT_MS })

// ---- Dashboard ----
export const fetchDashboard = () =>
  api.get<DashboardData>('/dashboard')

export const fetchModelFiles = () =>
  api.get<ModelFilesResponse>('/models/files')

export const deleteModelFile = (payload: { topic: 'staging' | 'dimension' | 'fact'; filename: string }) =>
  api.post<{ success: boolean; deleted: string }>('/models/files/delete', payload)

// ---- Governance / Metadata ----
export const fetchModelGraph = () =>
  api.get<ModelGraphData>('/model-graph')

export const fetchModelImpact = (modelId: string) =>
  api.get<ModelImpactData>(`/model-impact/${encodeURIComponent(modelId)}`)

export const fetchColumnLineage = (params: { model: string; deep?: boolean; max_depth?: number }) =>
  api.get<ColumnLineageData>('/lineage/column-level', { params })

export const fetchSemanticRegistry = () =>
  api.get<SemanticRegistryData>('/semantic/registry')

export const saveSemanticMetrics = (metrics: SemanticMetric[]) =>
  api.post<{ success: boolean; count: number; path: string }>('/semantic/metrics', { metrics })

export const fetchMetadata = () =>
  api.get<MetadataResponse>('/metadata')

export const refreshMetadata = () =>
  api.post<MetadataRefreshResponse>('/metadata/refresh')

export const fetchDataDictionary = () =>
  api.get<DataDictionaryResponse>('/docs/data-dictionary')

export const generateDocsArtifacts = (payload?: {
  dbt?: boolean
  lineage_html?: boolean
  data_dictionary?: boolean
}) => api.post<DocsGenerateResponse>('/docs/generate', payload ?? {})

// ---- Export ----
export const exportModels = (payload: Record<string, unknown>) =>
  api.post('/export', payload)
