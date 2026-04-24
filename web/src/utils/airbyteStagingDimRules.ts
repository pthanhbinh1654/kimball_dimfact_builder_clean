import type { ColumnInfo } from '@/types'

/**
 * Luồng Airbyte → raw → staging → dim (staging đã chuẩn hoá CDC):
 * ưu tiên cột thời gian phản ánh thay đổi nguồn / CDC, không dùng cursor số làm "timestamp".
 */
const CHANGE_TIMESTAMP_PRIORITY = [
  'cdc_updated_at',
  'modifiedDate',
  'modified_at',
  'updated_at',
  'updatedAt',
  'last_modified_at',
  'last_updated_at',
  'change_timestamp',
  '_airbyte_extracted_at',
  '_airbyte_emitted_at',
  '_airbyte_normalized_at',
  'createDate',
  'created_at',
  'createdAt',
] as const

/** Cột kỹ thuật CDC / Airbyte / ETL — không đưa vào hash_diff (chỉ theo dõi thuộc tính nghiệp vụ). */
export function isExcludedFromHashDiff(columnName: string): boolean {
  const n = columnName.trim()
  if (!n) return true
  const lower = n.toLowerCase()
  if (lower.startsWith('_ab_')) return true
  if (lower.startsWith('_airbyte_')) return true
  if (lower.startsWith('cdc_')) return true
  if (lower === 'etl_batch_id') return true
  if (lower === 'is_deleted') return true
  if (lower === 'deleted_at') return true
  return false
}

export function pickAirbyteStagingChangeTimestamp(cols: ColumnInfo[]): string {
  if (!cols.length) return ''
  const byLower = new Map<string, ColumnInfo>()
  for (const c of cols) byLower.set(c.name.toLowerCase(), c)
  for (const want of CHANGE_TIMESTAMP_PRIORITY) {
    const hit = byLower.get(want.toLowerCase())
    if (hit) return hit.name
  }
  const typePat = /date|time|stamp/i
  const namePat = /updated|modified|cdc|airbyte|_at$|_dt$|_date$/i
  const byHeuristic =
    cols.find(c => typePat.test(c.type) && namePat.test(c.name)) ||
    cols.find(c => typePat.test(c.type))
  return byHeuristic?.name ?? ''
}

/** Cột đầu ra đã chọn, trừ NK, timestamp đổi, và cột kỹ thuật. */
export function computeHashDiffColumns(
  selectedOutput: string[],
  naturalKey: string | string[],
  changeTimestampColumn: string,
): string[] {
  const nkSet = new Set(
    (Array.isArray(naturalKey) ? naturalKey : [naturalKey])
      .map((v) => (v || '').trim())
      .filter(Boolean),
  )
  const ts = (changeTimestampColumn || '').trim()
  const out: string[] = []
  const seen = new Set<string>()
  for (const name of selectedOutput) {
    if (!name || seen.has(name)) continue
    if (nkSet.has(name) || name === ts) continue
    if (isExcludedFromHashDiff(name)) continue
    seen.add(name)
    out.push(name)
  }
  return out.sort((a, b) => a.localeCompare(b))
}
