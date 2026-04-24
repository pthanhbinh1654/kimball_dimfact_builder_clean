import { dbtWriteAndRun } from '@/api'
import type { ConflictItem } from '@/composables/dbtConflict'
import { requestConflictChoice } from '@/composables/dbtConflict'

function applyRename(payload: Record<string, unknown>, oldName: string, newName: string): Record<string, unknown> {
  const p = { ...payload }
  if (Array.isArray(p.models)) {
    p.models = (p.models as Array<{ name?: string; sql?: string }>).map((m) =>
      m.name === oldName ? { ...m, name: newName } : m,
    )
  } else if (p.name === oldName) {
    p.name = newName
  }
  return p
}

export type DbtPersistRunOptions = {
  /** Ghi đè file đã có (không 409 / không modal) */
  overwrite_models?: boolean
  /** Bỏ qua model đã có file .sql — không ghi, không dbt run cho model đó */
  skip_existing?: boolean
  /**
   * 409 và user bấm Hủy trên modal:
   * - throw: ném lỗi (mặc định, dùng cho Chạy dbt từng model)
   * - skip: trả về user_cancelled, không throw (dùng cho Chạy tất cả → chạy tiếp bảng sau)
   */
  onConflictCancel?: 'throw' | 'skip'
  /** Nội bộ — không dùng từ view */
  _dbtPersistSplit?: boolean
}

/**
 * Staging nhiều model trong một body → gọi API từng model một.
 * Mỗi lần 409 tối đa một file → modal «Trùng file» xử lý từng cái (ghi đè / đổi tên), giống chạy dbt tuần tự.
 */
async function dbtPersistRunStagingMultiSequential(
  payload: Record<string, unknown>,
  options?: DbtPersistRunOptions,
): Promise<Record<string, unknown>> {
  const raw = payload.models as Array<{ name?: string; sql?: unknown }> | undefined
  const models = (raw ?? []).filter(
    (m): m is { name: string; sql: string } =>
      Boolean(m?.name && typeof m.name === 'string' && m.sql != null && typeof m.sql === 'string'),
  )
  if (models.length <= 1) {
    const single = models[0]
    const onePayload = { ...payload } as Record<string, unknown>
    delete onePayload.models
    if (single) {
      onePayload.name = single.name
      onePayload.sql = single.sql
    }
    return dbtPersistRun(onePayload, { ...options, _dbtPersistSplit: true })
  }

  const base: Record<string, unknown> = { ...payload }
  delete base.models

  const stdouts: string[] = []
  const stderrs: string[] = []
  const modelsRun: string[] = []
  let allOk = true
  let batchId = ''
  let runId = ''

  for (const m of models) {
    const onePayload = { ...base, kind: 'staging', name: m.name, sql: m.sql }
    const r = await dbtPersistRun(onePayload, { ...options, _dbtPersistSplit: true })
    if (r.user_cancelled) {
      continue
    }
    if (r.skipped_existing) {
      stdouts.push(
        (typeof r.message === 'string' && r.message) ||
          `⏭ Bỏ qua ${m.name} (skip_existing).`,
      )
      if (r.success === false) {
        allOk = false
      }
      continue
    }
    if (r.success === false) {
      allOk = false
    }
    const outLine = String(r.stdout || '').trim()
    const errLine = String(r.stderr || '').trim()
    if (outLine) {
      stdouts.push(outLine)
    }
    if (errLine) {
      stderrs.push(errLine)
    }
    if (Array.isArray(r.models_run)) {
      modelsRun.push(...(r.models_run as string[]))
    } else {
      modelsRun.push(m.name)
    }
    if (typeof r.batch_id === 'string' && r.batch_id) {
      batchId = r.batch_id
    }
    if (typeof r.run_id === 'string' && r.run_id) {
      runId = r.run_id
    }
  }

  return {
    success: allOk,
    models_run: modelsRun,
    stdout: stdouts.join('\n---\n'),
    stderr: stderrs.join('\n---\n'),
    ...(batchId ? { batch_id: batchId } : {}),
    ...(runId ? { run_id: runId } : {}),
    persisted: true,
  }
}

/**
 * Ghi model + dbt run với persist mặc định; 409 → hỏi ghi đè / đổi tên qua modal toàn app
 * (trừ khi overwrite_models / skip_existing).
 */
export async function dbtPersistRun(
  payload: Record<string, unknown>,
  options?: DbtPersistRunOptions,
): Promise<Record<string, unknown>> {
  const opt = options
  const kind = String(payload.kind || '').toLowerCase()
  const modelsArr = payload.models
  if (
    !opt?._dbtPersistSplit &&
    kind === 'staging' &&
    Array.isArray(modelsArr) &&
    modelsArr.length > 1
  ) {
    return dbtPersistRunStagingMultiSequential(payload, opt)
  }

  let body: Record<string, unknown> = { ...payload, persist_models: true }
  if (options?.overwrite_models) body.overwrite_models = true
  if (options?.skip_existing) body.skip_existing = true
  const onConflictCancel = options?.onConflictCancel ?? 'throw'

  for (;;) {
    try {
      const { data } = await dbtWriteAndRun(body)
      return data as Record<string, unknown>
    } catch (e: unknown) {
      const err = e as { response?: { status?: number; data?: { conflicts?: ConflictItem[] } } }
      if (err.response?.status !== 409) throw e
      const conflicts = err.response?.data?.conflicts ?? []
      const choice = await requestConflictChoice(conflicts)
      if (choice === 'cancel') {
        if (onConflictCancel === 'skip') {
          return {
            success: false,
            user_cancelled: true,
            stdout: '',
            stderr: '',
            models_run: [] as string[],
          }
        }
        throw new Error('Đã hủy')
      }
      if (choice === 'overwrite') {
        body = { ...body, overwrite_models: true }
        continue
      }
      const first = conflicts[0]
      if (!first) throw e
      body = {
        ...applyRename(body, first.name, choice.renameTo),
        persist_models: true,
      }
      delete body.overwrite_models
      continue
    }
  }
}
