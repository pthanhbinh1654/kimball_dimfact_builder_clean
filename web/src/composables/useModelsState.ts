import { computed, onMounted, ref, watch } from 'vue'
import {
  extractApiError,
  modelsApi,
  type DimLookup,
  type JoinSpec,
  type ModelSummary,
  type StagingTableOverride,
} from '@/api/v2'
import { useStudioStore } from '@/stores/studio'

export function useModelsState() {
  const studio = useStudioStore()

  const activeTab = ref<'staging' | 'dimension' | 'fact'>('staging')
  const previewTab = ref<'visual' | 'sql'>('visual')
  const busy = ref(false)
  const errorMsg = ref('')
  const successMsg = ref('')
  const previewSql = ref('')
  const previewTitle = ref('Xem trước SQL')
  const previewTarget = ref<{ layer: 'staging' | 'marts'; name: string } | null>(null)
  const editingSql = ref(false)
  const editedSql = ref('')

  // --- Tab A: Bulk Staging ---
  const selectedSourceTables = ref<string[]>([])
  const stagingOverrides = ref<Record<string, StagingTableOverride>>({})
  const normalizeSnake = ref(true)
  const addPkTests = ref(true)
  const autoDedup = ref(false)
  const detectSoftDelete = ref(true)
  const filterDeleted = ref(false)
  const stgSourceName = ref('shop')
  const stgMaterialized = ref<'view' | 'table'>('view')

  // --- Tab B: Dimension ---
  const dimStaging = ref('')
  const dimName = ref('')
  const dimBk = ref('')
  const dimExtraBks = ref<string[]>([])
  const showDimCombo = ref(false)
  const dimAttrs = ref<string[]>([])
  const dimJoins = ref<JoinSpec[]>([])
  const dimUnknownRow = ref(true)
  const dimScd2 = ref(false)
  const dimScdStrategy = ref<'timestamp' | 'check'>('timestamp')
  const dimScdUpdatedAt = ref('')

  // --- Tab C: Fact ---
  const fctMode = ref<'standard' | 'union'>('standard')
  const fctStaging = ref('')
  const fctName = ref('')
  const fctGrain = ref('')
  const fctExtraGrains = ref<string[]>([])
  const showFctCombo = ref(false)
  const fctMeasures = ref<string[]>([])
  const fctJoins = ref<JoinSpec[]>([])
  const fctEventDate = ref('')
  const fctEventDateSource = ref<'base' | 'sec'>('base')
  const fctLookups = ref<DimLookup[]>([])
  const fctCoalesceUnknown = ref(true)
  const fctIsFactless = ref(false)
  const fctIncremental = ref(false)
  const fctIncrCol = ref('')
  const fctWhere = ref('')

  const dimAllBks = computed(() => [dimBk.value, ...dimExtraBks.value].filter(Boolean))
  const fctAllGrains = computed(() => [fctGrain.value, ...fctExtraGrains.value].filter(Boolean))
  const stagingModels = computed(() => studio.models.filter((m) => m.layer === 'staging'))
  const dimModels = computed(() => studio.models.filter((m) => m.kind === 'dimension'))
  const factModels = computed(() => studio.models.filter((m) => m.kind === 'fact'))
  const dimBaseCols = computed(() => stagingModels.value.find((m) => m.name === dimStaging.value)?.columns || [])
  const fctBaseCols = computed(() => stagingModels.value.find((m) => m.name === fctStaging.value)?.columns || [])
  const fctFirstJoinCols = computed(
    () => stagingModels.value.find((m) => m.name === fctJoins.value[0]?.model)?.columns || [],
  )

  watch(
    () => studio.tables,
    (list) => {
      selectedSourceTables.value = list.filter((t) => t.kind === 'table').map((t) => t.name)
    },
    { immediate: true },
  )

  watch(
    () => studio.activeSchema,
    (sch) => {
      if (sch) stgSourceName.value = sch.replace(/^raw_/, '').toLowerCase()
    },
    { immediate: true },
  )

  watch(dimStaging, (name) => {
    const m = stagingModels.value.find((x) => x.name === name)
    if (!m) return
    const entity = name.includes('__') ? name.split('__').slice(1).join('_') : name.replace(/^stg_/, '')
    dimName.value = `dim_${entity}`
    const pk = m.columns.find((c) => c === 'id' || c.endsWith('_id')) || m.columns[0] || ''
    dimBk.value = pk
    dimExtraBks.value = []
    showDimCombo.value = false
    dimJoins.value = []
    dimAttrs.value = m.columns.filter((c) => c !== pk)
    dimScd2.value = false
    dimScdUpdatedAt.value =
      m.columns.find((c) => /(updated|modified|loaded)_at$/i.test(c)) ||
      m.columns.find((c) => c.endsWith('_at')) ||
      ''
  })

  watch(dimBk, (bk) => {
    dimExtraBks.value = dimExtraBks.value.filter((c) => c !== bk)
  })

  watch(fctGrain, (gr) => {
    fctExtraGrains.value = fctExtraGrains.value.filter((c) => c !== gr)
  })

  watch(fctAllGrains, (grains) => {
    if (grains.length > 0) fctMeasures.value = fctMeasures.value.filter((c) => !grains.includes(c))
  })

  watch(fctStaging, async (name) => {
    const m = stagingModels.value.find((x) => x.name === name)
    if (!m) return
    const entity = name.includes('__') ? name.split('__').slice(1).join('_') : name.replace(/^stg_/, '')
    fctName.value = `fct_${entity}`
    const entitySing = entity.replace(/s$/, '')
    const exactPk = m.columns.find(
      (c) => c === 'id' || c === `${entitySing}_id` || c === `${entitySing.split('_').pop()}_id`,
    )
    const c0 = m.columns[0] || ''
    const c1 = m.columns[1] || ''
    const isCombo =
      !exactPk &&
      /(^ma_|^so_|_code$|_id$|_no$|_key$|_date$)/i.test(c0) &&
      /(_no$|_seq$|_line$|_item$|_idx$|_id$)/i.test(c1) &&
      c0 !== c1
    fctGrain.value = exactPk || c0
    fctExtraGrains.value = isCombo ? [c1] : []
    showFctCombo.value = isCombo
    fctJoins.value = []
    const grainSet = new Set([fctGrain.value, ...fctExtraGrains.value])
    fctMeasures.value = m.columns.filter(
      (c) =>
        !grainSet.has(c) &&
        !c.endsWith('_id') &&
        !c.endsWith('_pk') &&
        !c.endsWith('_at') &&
        !c.endsWith('_date') &&
        /(amount|price|qty|quantity|total|cost|fee|discount|revenue|count|duration|balance|limit|hours|weight)/i.test(c),
    )
    fctEventDate.value = m.columns.find((c) => c.endsWith('_date') || c.endsWith('_at')) || ''
    fctEventDateSource.value = 'base'
    fctIsFactless.value = fctMeasures.value.length === 0
    fctIncremental.value = false
    fctIncrCol.value =
      m.columns.find((c) => /(updated|modified|loaded)_at$/i.test(c)) ||
      m.columns.find((c) => c.endsWith('_at') || c.endsWith('_ts')) ||
      ''
    await refreshSuggestedJoins()
  })

  watch(
    () => fctJoins.value[0]?.model,
    async (secModel) => {
      if (secModel) {
        const secCols = stagingModels.value.find((x) => x.name === secModel)?.columns || []
        const secDate = secCols.find((c) => c.endsWith('_date'))
        if (secDate) {
          fctEventDate.value = secDate
          fctEventDateSource.value = 'sec'
        }
      }
      await refreshSuggestedJoins()
    },
  )

  function normalizeModelInput(kind: 'dim' | 'fct') {
    if (kind === 'dim' && dimName.value.trim()) {
      dimName.value = `dim_${dimName.value.trim().toLowerCase().replace(/^(dim_)+/, '')}`
    }
    if (kind === 'fct' && fctName.value.trim()) {
      fctName.value = `fct_${fctName.value.trim().toLowerCase().replace(/^(fct_|fact_)+/, '')}`
    }
  }

  function toggleAllSourceTables(selectAll: boolean) {
    selectedSourceTables.value = selectAll
      ? studio.tables.filter((t) => t.kind === 'table').map((t) => t.name)
      : []
  }

  async function handleBulkStaging() {
    errorMsg.value = ''
    successMsg.value = ''
    busy.value = true
    try {
      const tablesPayload = selectedSourceTables.value.map((tname) => {
        const ov = stagingOverrides.value[tname]
        if (!ov) return tname
        return {
          name: tname,
          pk_columns: ov.pk_columns,
          dedup_keys: autoDedup.value ? ov.dedup_keys : [],
          dedup_order_by: ov.dedup_order_by,
          soft_delete_column: ov.soft_delete_column,
          where_clause: ov.where_clause,
        }
      })
      const { data } = await modelsApi.bulkStaging({
        source_schema: studio.activeSchema,
        source_name: stgSourceName.value || 'raw',
        tables: tablesPayload,
        materialized: stgMaterialized.value,
        normalize_snake_case: normalizeSnake.value,
        add_pk_tests: addPkTests.value,
        auto_dedup: autoDedup.value,
        detect_soft_delete: detectSoftDelete.value,
        filter_deleted: filterDeleted.value,
      })
      await studio.refreshModels()
      const first = data.created[0]
      if (first) {
        previewTitle.value = first.model_name
        previewSql.value = first.sql
        previewTarget.value = { layer: 'staging', name: first.model_name }
        editingSql.value = false
      }
      successMsg.value = `Đã tạo ${data.count} bảng Staging chuẩn dbt (kèm _sources.yml & kiểm tra khóa chính).`
    } catch (err) {
      errorMsg.value = extractApiError(err)
    } finally {
      busy.value = false
    }
  }

  function dimPayload() {
    normalizeModelInput('dim')
    return {
      name: dimName.value,
      staging_model: dimStaging.value,
      business_keys: dimAllBks.value,
      attributes: dimAttrs.value.filter((c) => !dimAllBks.value.includes(c)),
      joins: dimJoins.value.filter((j) => j.model && j.left_col && j.right_col),
      include_unknown_row: dimUnknownRow.value,
      scd_type: dimScd2.value ? 2 : 1,
      scd_strategy: dimScdStrategy.value,
      scd_updated_at: dimScdUpdatedAt.value,
    }
  }

  async function handleDimAction(save: boolean) {
    errorMsg.value = ''
    successMsg.value = ''
    busy.value = true
    try {
      const { data } = save ? await modelsApi.saveDimension(dimPayload()) : await modelsApi.previewDimension(dimPayload())
      previewTitle.value = data.model_name
      previewSql.value = data.sql
      editingSql.value = false
      if (!save) previewTab.value = 'sql'
      if (save) {
        previewTarget.value = { layer: 'marts', name: data.model_name }
        await studio.refreshModels()
        successMsg.value = `Đã lưu Dimension '${data.model_name}'.`
      }
    } catch (err) {
      errorMsg.value = extractApiError(err)
    } finally {
      busy.value = false
    }
  }

  async function handleCreateDimDate() {
    errorMsg.value = ''
    successMsg.value = ''
    busy.value = true
    try {
      const { data } = await modelsApi.createDimDate({ start_date: '2023-01-01', end_date: '2026-12-31' })
      previewTitle.value = data.model_name
      previewSql.value = data.sql
      previewTarget.value = { layer: 'marts', name: data.model_name }
      editingSql.value = false
      await studio.refreshModels()
      successMsg.value = 'Đã tạo sẵn bảng chiều thời gian dim_date (2023–2026).'
    } catch (err) {
      errorMsg.value = extractApiError(err)
    } finally {
      busy.value = false
    }
  }

  async function refreshSuggestedJoins() {
    if (!fctStaging.value) return
    try {
      const { data } = await modelsApi.suggestJoins(fctStaging.value, fctJoins.value[0]?.model || '')
      fctLookups.value = data.suggestions
    } catch (err) {
      console.debug('Auto join suggestions unavailable:', err)
    }
  }

  function addManualLookup() {
    const firstDim = dimModels.value.find((d) => d.name !== 'dim_date')
    if (!firstDim) return
    const sk = firstDim.columns.find((c) => c.endsWith('_sk')) || `${firstDim.name.slice(4)}_sk`
    const bk = firstDim.columns.find((c) => c !== sk) || ''
    fctLookups.value.push({
      dim_model: firstDim.name,
      dim_key: bk,
      dim_sk: sk,
      fact_fk: fctBaseCols.value.includes(bk) ? bk : fctBaseCols.value[0] || '',
      fk_source: 'base',
      constant_col: '',
      constant_value: '',
    })
  }

  function factPayload() {
    normalizeModelInput('fct')
    return {
      name: fctName.value,
      staging_model: fctStaging.value,
      grain_columns: fctAllGrains.value,
      measures: fctMeasures.value.filter((c) => !fctAllGrains.value.includes(c)),
      joins: fctJoins.value.filter((j) => j.model && j.left_col && j.right_col),
      event_date_column: fctEventDate.value,
      event_date_source: fctEventDateSource.value,
      dim_lookups: fctLookups.value,
      coalesce_unknown_sk: fctCoalesceUnknown.value,
      is_factless: fctIsFactless.value,
      where_clause: fctWhere.value,
      materialized: fctIncremental.value ? 'incremental' : 'table',
      incremental_column: fctIncremental.value ? fctIncrCol.value : '',
    }
  }

  async function handleUnionFactAction(save: boolean, payload: Record<string, unknown>) {
    errorMsg.value = ''
    successMsg.value = ''
    busy.value = true
    try {
      const { data } = save ? await modelsApi.saveUnionFact(payload) : await modelsApi.previewUnionFact(payload)
      previewTitle.value = data.model_name
      previewSql.value = data.sql
      editingSql.value = false
      if (!save) previewTab.value = 'sql'
      if (save) {
        previewTarget.value = { layer: 'marts', name: data.model_name }
        await studio.refreshModels()
        successMsg.value = `Đã lưu Fact hợp nhất UNION ALL '${data.model_name}'.`
      }
    } catch (err) {
      errorMsg.value = extractApiError(err)
    } finally {
      busy.value = false
    }
  }

  async function handleFactAction(save: boolean) {
    errorMsg.value = ''
    successMsg.value = ''
    busy.value = true
    try {
      const { data } = save ? await modelsApi.saveFact(factPayload()) : await modelsApi.previewFact(factPayload())
      previewTitle.value = data.model_name
      previewSql.value = data.sql
      editingSql.value = false
      if (!save) previewTab.value = 'sql'
      if (save) {
        previewTarget.value = { layer: 'marts', name: data.model_name }
        await studio.refreshModels()
        successMsg.value = `Đã lưu Fact '${data.model_name}'.`
      }
    } catch (err) {
      errorMsg.value = extractApiError(err)
    } finally {
      busy.value = false
    }
  }

  async function inspectExistingModel(m: ModelSummary) {
    errorMsg.value = ''
    try {
      const { data } = await modelsApi.get(m.layer, m.name)
      previewTitle.value = `${data.name} (${data.path})`
      previewSql.value = data.sql
      previewTarget.value = { layer: m.layer, name: m.name }
      editingSql.value = false
      previewTab.value = 'sql'
    } catch (err) {
      errorMsg.value = extractApiError(err)
    }
  }

  function startManualSqlEdit() {
    editedSql.value = previewSql.value
    editingSql.value = true
  }

  async function saveManualSqlEdit() {
    if (!previewTarget.value) return
    errorMsg.value = ''
    successMsg.value = ''
    busy.value = true
    try {
      const { data } = await modelsApi.updateSql(
        previewTarget.value.layer,
        previewTarget.value.name,
        editedSql.value,
      )
      previewSql.value = data.sql
      editingSql.value = false
      await studio.refreshModels()
      successMsg.value = `Đã lưu chỉnh sửa SQL thủ công cho '${data.name}' (SQLGlot hợp lệ).`
    } catch (err) {
      errorMsg.value = extractApiError(err)
    } finally {
      busy.value = false
    }
  }

  async function deleteExistingModel(m: ModelSummary) {
    errorMsg.value = ''
    try {
      await modelsApi.remove(m.layer, m.name)
      await studio.refreshModels()
      successMsg.value = `Đã xóa mô hình '${m.name}'.`
    } catch (err) {
      errorMsg.value = extractApiError(err)
    }
  }

  onMounted(async () => {
    await studio.refreshModels().catch((err) => {
      console.debug('Initial model list refresh skipped:', err)
    })
  })

  return {
    studio,
    activeTab, previewTab, busy, errorMsg, successMsg,
    previewSql, previewTitle, previewTarget, editingSql, editedSql,
    selectedSourceTables, stagingOverrides, normalizeSnake, addPkTests,
    autoDedup, detectSoftDelete, filterDeleted, stgSourceName, stgMaterialized,
    dimStaging, dimName, dimBk, dimExtraBks, showDimCombo, dimAttrs,
    dimJoins, dimUnknownRow, dimScd2, dimScdStrategy, dimScdUpdatedAt,
    fctMode, fctStaging, fctName, fctGrain, fctExtraGrains, showFctCombo,
    fctMeasures, fctJoins, fctEventDate, fctEventDateSource, fctLookups,
    fctCoalesceUnknown, fctIsFactless, fctIncremental, fctIncrCol, fctWhere,
    dimAllBks, fctAllGrains, stagingModels, dimModels, factModels,
    dimBaseCols, fctBaseCols, fctFirstJoinCols,
    normalizeModelInput, toggleAllSourceTables, handleBulkStaging,
    handleDimAction, handleCreateDimDate, refreshSuggestedJoins, addManualLookup,
    handleUnionFactAction, handleFactAction, inspectExistingModel,
    startManualSqlEdit, saveManualSqlEdit, deleteExistingModel,
  }
}

export type ModelsState = ReturnType<typeof useModelsState>
