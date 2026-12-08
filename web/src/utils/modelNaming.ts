/**
 * normalizeDbtModelName: safe dbt identifier.
 * Staging stays `stg_<source_table>` (fixed in UI). Dim/Fact: editable `dim_` / `fact_` model name = SQL file stem and default DB relation.
 */
export function normalizeDbtModelName(raw: string): string {
  const s = (raw || '').trim()
  if (!s) return ''
  const noDiacritics = s.normalize('NFD').replace(/[\u0300-\u036f]/g, '')
  const cleaned = noDiacritics
    .replace(/\s+/g, '_')
    .replace(/[^A-Za-z0-9_]/g, '_')
    .replace(/_+/g, '_')
  return cleaned.toLowerCase()
}

/**
 * Idempotently ensure a single `dim_` or `fact_` prefix (never creates `dim_dim_*` or `fact_fact_*`).
 */
export function ensureDbtModelPrefix(prefix: 'dim_' | 'fact_', raw: string): string {
  const normalized = normalizeDbtModelName(raw)
  if (!normalized) return ''
  const repeatedPrefixRe = new RegExp(`^(?:${prefix})+`, 'i')
  const stripped = normalized.replace(repeatedPrefixRe, '')
  if (!stripped) return ''
  return `${prefix}${stripped}`
}

/**
 * Tên dim_/fact_ từ bảng nguồn đầu: bỏ tiền tố stg_/raw_/… rồi normalize.
 */
export function dbtModelNameFromFirstTable(prefix: 'dim_' | 'fact_', sourceTable: string): string {
  const t = (sourceTable || '').trim()
  if (!t) return ''
  const base = t.replace(/^(stg_|raw_|src_|staging_)/i, '')
  return ensureDbtModelPrefix(prefix, base)
}
