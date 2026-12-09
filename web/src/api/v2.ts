import axios from 'axios'

const http = axios.create({
  baseURL: '/api',
  timeout: 120000,
})

export interface DialectOption {
  key: string
  label: string
  default_port: number
}

export interface ConnectionInfo {
  db_type: string
  host: string
  port: number
  database: string
  user: string
  source_schema: string
  staging_schema: string
  target_schema: string
  version?: string
  latency_ms?: number
  execution_mode?: 'native_dbt' | 'builtin_dag'
}

export interface SavedProfile {
  name: string
  db_type: string
  host: string
  port: number
  database: string
  user: string
  source_schema?: string
  target_schema?: string
}

export interface TableItem {
  name: string
  kind: 'table' | 'view'
  row_count: number | null
}

export interface ColumnMeta {
  name: string
  suggested_name: string
  type: string
  nullable: boolean
  is_pk: boolean
  is_numeric: boolean
  is_date: boolean
}

export interface PolymorphicCandidate {
  type_column: string
  type_column_snake: string
  fk_column: string
  fk_column_snake: string
  distinct_values: string[]
}

export interface TableDetail {
  schema: string
  table: string
  columns: ColumnMeta[]
  primary_keys: string[]
  foreign_keys: Array<{
    columns: string[]
    referred_schema: string
    referred_table: string
    referred_columns: string[]
  }>
  suggested_pk: string
  suggested_date: string
  suggested_soft_delete?: string
  polymorphic_candidates?: PolymorphicCandidate[]
  role_hint: 'dimension' | 'fact'
  preview: {
    columns: string[]
    rows: unknown[][]
    row_count: number | null
    preview_limit: number
  }
}

export interface ModelSummary {
  name: string
  layer: 'staging' | 'marts'
  kind: 'staging' | 'dimension' | 'fact'
  path: string
  lines: number
  columns: string[]
  sources: string[]
  refs: string[]
  sql_valid: boolean
}

export interface DimLookup {
  dim_model: string
  dim_key: string
  dim_sk: string
  output_alias?: string
  fact_fk: string
  fk_source: string
  constant_col?: string
  constant_value?: string
}

export interface JoinSpec {
  left_source?: string
  model: string
  left_col: string
  right_col: string
  extra_on?: Array<{ left_col: string; right_col: string }>
  attributes?: string[]
  constant_col?: string
  constant_value?: string
}

export interface StagingTableOverride {
  name: string
  pk_columns: string[]
  dedup_keys: string[]
  dedup_order_by: string
  soft_delete_column: string
  where_clause: string
}

export interface RunModelResult {
  name: string
  layer: string
  schema: string
  materialized: string
  status: 'pending' | 'running' | 'pass' | 'fail'
  duration_sec: number
  row_count: number | null
  error: string | null
}

export interface RunTestResult {
  name: string
  status: 'pass' | 'fail'
  failures: number
  duration_sec: number
  error: string | null
}

export interface RunProgress {
  completed: number
  total: number
  percent: number
  current_item: string
}

export interface RunRecord {
  run_id: string
  status: 'running' | 'success' | 'failed'
  db_type: string
  execution_mode: string
  started_at: string
  finished_at: string | null
  duration_sec: number
  progress?: RunProgress
  models: RunModelResult[]
  tests: RunTestResult[]
  logs: string[]
  error: string | null
}

export interface LineageNode {
  id: string
  name: string
  label: string
  layer: 'source' | 'staging' | 'dimension' | 'fact'
  path?: string
  columns: string[]
  sql_valid?: boolean
}

export interface LineageEdge {
  from: string
  to: string
  keys?: string[]
}

export interface LineageGraph {
  nodes: LineageNode[]
  edges: LineageEdge[]
  summary: { source: number; staging: number; dimension: number; fact: number }
}

export function extractApiError(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const data = err.response?.data as { error?: string } | undefined
    if (data?.error) return data.error
    return err.message || 'Không thể kết nối tới máy chủ.'
  }
  return err instanceof Error ? err.message : String(err)
}

export const sourcesApi = {
  status: () =>
    http.get<{
      connected: boolean
      connection: ConnectionInfo | null
      dialects: DialectOption[]
      saved_profiles: SavedProfile[]
    }>('/sources/status'),
  connect: (payload: Record<string, unknown>) =>
    http.post<{ success: boolean; connection: ConnectionInfo; schemas: string[] }>(
      '/sources/connect',
      payload,
    ),
  disconnect: () => http.post('/sources/disconnect'),
  quickDemo: (dbType: 'postgres' | 'mysql') =>
    http.post<{ success: boolean; connection: ConnectionInfo; schemas: string[] }>(
      '/sources/quick-demo',
      { db_type: dbType },
    ),
  schemas: () => http.get<{ schemas: string[] }>('/sources/schemas'),
  tables: (schema: string) =>
    http.get<{ schema: string; tables: TableItem[] }>('/sources/tables', { params: { schema } }),
  tableDetail: (schema: string, table: string, limit = 10) =>
    http.get<TableDetail>('/sources/table-detail', { params: { schema, table, limit } }),
}

export const modelsApi = {
  list: () => http.get<{ models: ModelSummary[]; count: number }>('/models'),
  get: (layer: string, name: string) =>
    http.get<{ name: string; layer: string; path: string; sql: string; columns: string[] }>(
      `/models/${layer}/${name}`,
    ),
  updateSql: (layer: string, name: string, sql: string) =>
    http.put<{ success: boolean; name: string; layer: string; path: string; sql: string; columns: string[] }>(
      `/models/${layer}/${name}`,
      { sql },
    ),
  remove: (layer: string, name: string) => http.delete(`/models/${layer}/${name}`),
  bulkStaging: (payload: Record<string, unknown>) =>
    http.post<{ success: boolean; count: number; created: Array<{ model_name: string; sql: string }> }>(
      '/models/staging/generate-bulk',
      payload,
    ),
  previewDimension: (payload: Record<string, unknown>) =>
    http.post<{ success: boolean; model_name: string; sql: string }>('/models/dimension/preview', payload),
  saveDimension: (payload: Record<string, unknown>) =>
    http.post<{ success: boolean; model_name: string; sql: string }>('/models/dimension/save', payload),
  createDimDate: (payload: Record<string, unknown>) =>
    http.post<{ success: boolean; model_name: string; sql: string }>('/models/dimension/date', payload),
  previewFact: (payload: Record<string, unknown>) =>
    http.post<{ success: boolean; model_name: string; sql: string }>('/models/fact/preview', payload),
  saveFact: (payload: Record<string, unknown>) =>
    http.post<{ success: boolean; model_name: string; sql: string }>('/models/fact/save', payload),
  previewUnionFact: (payload: Record<string, unknown>) =>
    http.post<{ success: boolean; model_name: string; sql: string }>('/models/fact/union-preview', payload),
  saveUnionFact: (payload: Record<string, unknown>) =>
    http.post<{ success: boolean; model_name: string; sql: string }>('/models/fact/union-save', payload),
  suggestJoins: (stagingModel: string, joinModel = '') =>
    http.get<{ suggestions: DimLookup[]; polymorphic?: Array<{ type_column: string; fk_column: string; distinct_values: string[] }> }>(
      '/models/suggest-joins',
      { params: { staging_model: stagingModel, join_model: joinModel } },
    ),
}

export const runsApi = {
  start: (select: string[] = []) => http.post<{ success: boolean; run: RunRecord }>('/runs/start', { select }),
  latest: () => http.get<{ run: RunRecord | null }>('/runs/latest'),
  get: (runId: string) => http.get<{ run: RunRecord }>(`/runs/${runId}`),
  previewOutput: (schema: string, table: string, limit = 20) =>
    http.get<{ schema: string; table: string; columns: string[]; rows: unknown[][]; row_count: number | null }>(
      '/runs/preview-output',
      { params: { schema, table, limit } },
    ),
}

export const lineageApi = {
  get: () => http.get<LineageGraph>('/lineage'),
}
