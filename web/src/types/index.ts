// ---- Database ----
export interface ColumnInfo {
    name: string
    type: string
    is_primary?: boolean
    is_pk?: boolean
    table?: string
  }
  
  // ---- Staging ----
  export interface BusinessRule {
    type: 'date_swap' | 'range_check' | 'value_map' | 'custom_expr'
    description?: string
    col_a?: string
    col_b?: string
    column?: string
    value?: string
  }
  
  /** Per-column transformation (cast and/or expression override) */
  export interface ColumnTransform {
    cast?: string         // e.g. "INTEGER", "DATE", "VARCHAR(100)"
    expression?: string   // SQL expression, e.g. "UPPER(name)" or "amount / 100"
  }
  
  /** dbt test rule for a column */
  export interface DataQualityRule {
    column: string
    test: 'not_null' | 'unique' | 'accepted_values' | 'expression' | 'range' | 'relationships'
    values?: string    // comma-separated for accepted_values
    expression?: string
    min?: string
    max?: string
    ref_model?: string    // for relationships test
    ref_column?: string   // for relationships test
  }
  
  /** Source freshness config (generates dbt sources.yml freshness block) */
  export interface SourceFreshness {
    loaded_at_field: string
    warn_after_hours: number
    error_after_hours: number
  }
  
  export interface StagingConfig {
    table_name: string
    source_name?: string
    source_schema?: string
    pk_columns: string[]
    fk_columns: string[]
    exclude_columns: string[]
    rename_map: Record<string, string>
    exclude_system_cols: boolean
    cdc_soft_delete: boolean
    materialization: 'view' | 'table' | 'incremental'
    business_rules: BusinessRule[]
    grain_columns: string[]
    // New in v2
    column_transforms?: Record<string, ColumnTransform>
    data_quality_rules?: DataQualityRule[]
    source_freshness?: SourceFreshness | null
  }
  
  export interface StagingPreview {
    success: boolean
    table: string
    sql: string
    // Backward compatibility keys from server (same content as sql)
    sql_full_history?: string
    sql_latest_dedup?: string
    column_count: number
    pk_columns: string[]
    fk_columns: string[]
  }
  
  // ---- Dimension ----
  
  /** Sub-condition: column↔column (A.a = B.b) */
  export interface JoinSubConditionColumn {
    type: 'column'
    left_column: string
    right_column: string
  }
  
  /** Sub-condition: column=constant (A.className = 'value') */
  export interface JoinSubConditionConstant {
    type: 'constant'
    table: string   // bảng chứa cột (left_table hoặc right_table)
    column: string
    value: string
  }
  
  export type JoinSubCondition = JoinSubConditionColumn | JoinSubConditionConstant
  
  /** Một JOIN giữa left_table và right_table; có thể có nhiều điều kiện con (AND). */
  export interface JoinCondition {
    /** Fact: chỉ LEFT/INNER/RIGHT — không FULL OUTER/CROSS (tránh phá grain / Cartesian). */
    join_type: 'INNER' | 'LEFT' | 'RIGHT'
    left_table: string
    right_table: string
    conditions: JoinSubCondition[]
  }
  
  /** @deprecated Định dạng cũ: 1 row = 1 điều kiện column↔column. Dùng để migrate. */
  export interface JoinConditionLegacy {
    join_type?: 'INNER' | 'LEFT' | 'RIGHT'
    left_table: string
    left_column: string
    right_table: string
    right_column: string
  }
  
  export interface SelectedColumn {
    name: string
    table: string
  }
  
  export interface JunkSource {
    table_name: string
    columns: ColumnInfo[]
    selected_columns: string[]
  }
  
  export interface DimensionConfig {
    name: string
    source_tables: string[]
    selected_columns: SelectedColumn[]
    join_columns: string[]
    join_conditions: JoinCondition[]
    hash_columns: string[]
    scd_type: 0 | 1 | 2 | 3 | 6
    natural_key: string
    natural_keys?: string[]
    source_name?: string
    change_timestamp_column: string
    materialization: 'table' | 'view' | 'incremental'
    scd0_columns: string[]
    scd3_columns: string[]
    audit_columns: boolean
    // Surrogate key strategy
    surrogate_key_strategy?: 'hash' | 'identity' | 'uuid' | 'sequence'
    // Role-playing alias (used when a dimension is referenced multiple times)
    role_playing_aliases?: string[]
    // Date Dimension
    date_start_year?: number
    date_end_year?: number
    date_locale?: 'vi' | 'en'
    // Junk Dimension
    junk_sources?: JunkSource[]
  }
  
  export interface DimensionPreview {
    success: boolean
    sql: string
    column_count: number
    validation: ValidationResult[]
    blocked: boolean
  }
  
  // ---- Fact ----
  export interface DimMapping {
    fact_column: string      // cột FK bên bảng fact (A.a)
    source_table?: string    // bảng nguồn cung cấp cột FK (khi fact có nhiều source)
    dim_name: string         // bảng dim được ánh xạ (B)
    natural_key: string      // cột key bên bảng dim (B.b)
    dim_sk_column?: string   // cột surrogate key bên dim (B.c)
    alias: string            // tên cột output trong fact (thường = SK)
    is_scd2: boolean
  }
  
  /** Expression-based derived metric (not a raw column) */
  export interface DerivedMetric {
    name: string         // output column name, e.g. "revenue"
    expression: string   // SQL expression, e.g. "price * quantity"
    description?: string
  }
  
  /** Suggested FK mapping for auto-discovery */
  export interface SuggestedMapping {
    fact_column: string
    suggested_dim: string
    confidence: 'high' | 'medium'
  }
  
  export interface FactAdditionalColumn {
    source_table: string
    source_column: string
    alias?: string
  }
  
  export interface FactConfig {
    name: string
    source_tables: string[]
    measure_columns: string[]
    join_columns: string[]
    join_conditions: JoinCondition[]
    grain: string
    grain_columns: string[]
    degenerate_dims: string[]
    dimension_mappings: DimMapping[]
    event_date_column: string
    incremental: boolean
    incremental_column: string
    incremental_strategy: 'append' | 'merge' | 'delete+insert'
    fact_type: 'transaction' | 'periodic_snapshot' | 'accumulating_snapshot'
    measure_additivity: Record<string, string>
    materialization: 'table' | 'view' | 'incremental'
    is_factless: boolean
    is_late_arriving: boolean
    hash_diff: boolean
    source_name?: string
    // Periodic snapshot
    snapshot_period?: 'daily' | 'weekly' | 'monthly'
    snapshot_measures?: Array<{
      column: string
      agg_function: 'sum' | 'count' | 'avg' | 'min' | 'max'
      alias?: string
    }>
    // Accumulating snapshot
    milestone_dates?: string[]
    // New in v2
    derived_metrics?: DerivedMetric[]
    additional_columns?: FactAdditionalColumn[]
    /** Source strategy for multi-source fact build */
    staging_latest_mode?: 'inline_dedup' | 'use_latest_models'
    /**
     * true (mặc định): pipeline snapshot — ref(stg_*), delete+insert theo grain, không CDC watermark ở fact;
     * join dim SCD2 bằng is_current nếu không có event_date.
     */
    staging_snapshot_pipeline?: boolean
  }
  
  export interface FactPreview {
    success: boolean
    sql: string
    measure_count: number
    validation: ValidationResult[]
    blocked: boolean
  }
  
  // ---- Pipeline ----
  export interface PipelineRunRequest {
    command: string
    run_tests: boolean
    allow_project_mutation?: boolean
    batch_id?: string
    run_id?: string
  }
  
  export interface PipelineRunResult {
    run_id: string
    status: 'started'
  }
  
  export interface DbtDiagnostic {
    severity: 'error' | 'warning' | 'info'
    error_type: 'compilation' | 'runtime' | 'database' | 'parsing' | 'unknown'
    resource_type?: string | null
    model?: string | null
    file?: string | null
    line?: number | null
    column?: number | null
    message: string
    snippet?: string | null
  }
  
  export interface TextArtifactPreview {
    path: string
    content: string
    truncated?: boolean
  }
  
  export interface DbtCommandResponse {
    success: boolean
    exit_code?: number
    select?: string | null
    stdout: string
    stderr?: string
    error?: string
    error_excerpt?: string
    diagnostics?: DbtDiagnostic[]
    models_passed?: number
    models_failed?: number
    failed_models?: string[]
    batch_id?: string
    run_id?: string
  }
  
  export interface DbtCompileResponse extends DbtCommandResponse {
    compiled_sql?: Array<{
      name: string
      path: string
      content: string
      truncated?: boolean
    }>
    compiled_sql_map?: Record<string, string>
    effective_model?: string | null
    yaml_preview?: {
      schema?: TextArtifactPreview | null
      sources?: TextArtifactPreview | null
    }
  }
  
  export interface PipelineLog {
    run_id: string
    batch_id?: string
    status: 'running' | 'done' | 'error'
    stdout: string
    stderr?: string
    models_passed: number
    models_failed: number
    failed_models?: string[]
    error_excerpt?: string
    diagnostics?: DbtDiagnostic[]
    started_at: string
    duration_s: number
    command?: string
    command_type?: 'run' | 'test' | 'compile' | 'custom'
    run_tests?: boolean
  }
  
  // ---- Dashboard ----
  export interface DashboardStats {
    staging: number
    dimensions: number
    facts: number
    sources?: number
    tests_count?: number
  }
  
  export interface ModelInfo {
    name: string
    path: string
    kind: 'staging' | 'dimension' | 'fact'
    modified?: string
  }
  
  export interface LineageData {
    staging: ModelInfo[]
    dimensions: ModelInfo[]
    facts: ModelInfo[]
    table_count: number
  }
  
  export interface RunHistoryEntry {
    run_id: string
    status: string
    started_at: string
    duration_s: number
    models_passed: number
    models_failed: number
    stdout?: string
  }
  
  export interface DashboardData {
    stats: DashboardStats
    run_history: RunHistoryEntry[]
    duration_trend?: Array<{ run_id: string; started_at: string; duration_s: number; status: string }>
    error_logs?: Array<{ run_id: string; status: string; error_excerpt?: string; failed_models?: string[] }>
    model_graph_summary?: { node_count?: number; edge_count?: number; model_count?: number }
  }
  
  export interface ModelFileItem {
    name: string
    filename: string
    path: string
    topic: 'staging' | 'dimension' | 'fact'
    modified_at?: string | null
  }
  
  export interface ModelFileTopic {
    id: 'staging' | 'dimension' | 'fact'
    label: string
    count: number
    files: ModelFileItem[]
  }
  
  export interface ModelFilesResponse {
    success: boolean
    topics: ModelFileTopic[]
  }
  
  // ---- Governance / Metadata ----
  export interface ModelGraphNode {
    id: string
    label: string
    kind: string
    model_type?: string
    path?: string | null
    owner?: string | null
    description?: string | null
    tags?: string[]
    domain?: string | null
    authoritative?: boolean
  }
  
  export interface ModelGraphEdge {
    from: string
    to: string
    type: string
    authoritative?: boolean
  }
  
  export interface ModelGraphSummary {
    node_count?: number
    edge_count?: number
    model_count?: number
    registry_model_count?: number
    has_cycles?: boolean
    cycle_count?: number
    canonical?: boolean
  }
  
  export interface ModelGraphData {
    success: boolean
    nodes: ModelGraphNode[]
    edges: ModelGraphEdge[]
    cycles?: string[][]
    summary?: ModelGraphSummary
  }
  
  export interface ModelImpactData {
    success: boolean
    model_id: string
    exists: boolean
    upstream: string[]
    downstream: string[]
    upstream_count?: number
    downstream_count?: number
  }
  
  export interface ColumnLineageInput {
    upstream: string
    column: string
  }
  
  export interface ColumnLineageMapping {
    output_column: string
    expression: string
    inputs: ColumnLineageInput[]
  }
  
  export interface ColumnLineageChainNode {
    model: string
    column: string
    kind?: string
    terminal?: string
  }
  
  export interface ColumnLineageData {
    success: boolean
    model: string
    kind?: string
    mappings: ColumnLineageMapping[]
    deep?: boolean
    max_depth?: number
    chains?: ColumnLineageChainNode[][]
    error?: string
  }
  
  export interface SemanticMetric {
    name: string
    sql: string
    description?: string
    dimensions?: string[]
    owner?: string
    tags?: string[]
  }
  
  export interface SemanticEntity {
    name: string
    owner?: string
    tags?: string[]
  }
  
  export interface SemanticRegistryData {
    success: boolean
    dimensions: SemanticEntity[]
    facts: SemanticEntity[]
    metrics: SemanticMetric[]
  }
  
  export interface MetadataColumn {
    name: string
    type: string
    description?: string
    tests?: unknown[]
  }
  
  export interface MetadataModel {
    name: string
    kind: string
    model_type?: string
    owner?: string
    domain?: string
    tags?: string[]
    description?: string
    path?: string
    columns?: MetadataColumn[]
    tests_count?: number
  }
  
  export interface MetadataRelationship {
    from: string
    to: string
    type: string
  }
  
  export interface MetadataStore {
    generated_at?: string
    models: MetadataModel[]
    relationships: MetadataRelationship[]
    lineage?: {
      table_level?: ModelGraphEdge[]
      cycles?: string[][]
      summary?: ModelGraphSummary
    }
    metrics?: SemanticMetric[]
    tests?: {
      total?: number
      by_model?: Record<string, number>
    }
  }
  
  export interface MetadataResponse {
    success: boolean
    metadata: MetadataStore
  }
  
  export interface MetadataRefreshResponse {
    success: boolean
    path: string
    generated_at?: string
    model_count?: number
    relationship_count?: number
  }
  
  export interface DataDictionaryResponse {
    success: boolean
    path: string
    markdown: string
    generated_at?: string
  }
  
  export interface DocsGenerateResponse {
    success: boolean
    generated_at?: string
    artifacts: Record<string, {
      success: boolean
      [k: string]: unknown
    }>
    graph_summary?: ModelGraphSummary
  }
  
  // ---- Common ----
  export interface ValidationResult {
    severity: 'FATAL' | 'ERROR' | 'WARNING' | 'INFO'
    rule: string
    message: string
    suggestion?: string
  }
  
  export type Theme = 'light' | 'dark'
  