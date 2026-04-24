import type { ColumnInfo, JoinCondition } from '@/types'
import { isExcludedFromHashDiff } from '@/utils/airbyteStagingDimRules'

/** Cột không dùng làm khóa join / FK gợi ý */
export function isTechnicalJoinOrFkName(name: string): boolean {
  return isExcludedFromHashDiff(name) || /^etl_/i.test(name)
}

function extractTableTokens(tableName?: string): string[] {
  if (!tableName) return []
  // Heuristic: strip common prefixes then take meaningful tokens.
  const core = String(tableName)
    .replace(/^dim_/i, '')
    .replace(/^fact_/i, '')
    .replace(/^stg_/i, '')
    .replace(/^staging_/i, '')
  const parts = core.split('_').filter(Boolean)
  const tokens = parts
    .map((p) => p.trim().toLowerCase())
    .filter((p) => p.length >= 3 && !/^\d+$/.test(p))
  // De-dup while preserving order
  return [...new Set(tokens)]
}

function stemifyJoinColumn(colName: string): string {
  // Normalize common SCD/Key suffixes so matching works for cases like:
  //   sukienId   <-> sukienId_nk
  return colName
    .replace(/_nk$/i, '')
    .replace(/_sk$/i, '')
    .replace(/_id$/i, '')
    .replace(/id$/i, '')
    .replace(/_fk$/i, '')
    .replace(/_/g, '')
    .toLowerCase()
}

/**
 * Chọn cặp cột join tốt nhất giữa hai bảng (ưu tiên trùng tên có ý nghĩa khóa, tránh cột mô tả chung).
 */
export function bestColumnJoinPair(
  leftCols: ColumnInfo[],
  rightCols: ColumnInfo[],
  leftTableName?: string,
  rightTableName?: string,
): { left_column: string; right_column: string; score: number } | null {
  const rightByLower = new Map<string, string>()
  for (const c of rightCols) rightByLower.set(c.name.toLowerCase(), c.name)

  const leftTokens = extractTableTokens(leftTableName)
  const rightTokens = extractTableTokens(rightTableName)
  const tokenBoost = (colName: string): number => {
    const lc = colName.toLowerCase()
    const any = (tokens: string[]) => tokens.some((t) => t && lc.includes(t))
    const idish = /(^|_)id($|_)|id_nk/i.test(lc) || /_nk$/i.test(lc)
    let s = 0
    if (rightTokens.length && any(rightTokens) && idish) s += 18
    if (leftTokens.length && any(leftTokens) && idish) s += 10
    return s
  }

  let best: { left_column: string; right_column: string; score: number } | null = null

  for (const lc of leftCols) {
    if (isTechnicalJoinOrFkName(lc.name)) continue
    const L = lc.name
    const rActual = rightByLower.get(L.toLowerCase())
    if (!rActual) continue
    let score = 100
    if (lc.is_primary) score += 40
    if (/id$/i.test(L) || /_id$/i.test(L) || /_key$/i.test(L) || /_fk$/i.test(L)) score += 35
    if (/^id$/i.test(L)) score += 10
    // Tránh ưu tiên cột mô tả / nội dung trùng tên giữa 2 bảng
    if (/noiDung|content|title|name|description|memo|note|text$/i.test(L)) score -= 80
    score += tokenBoost(L) + tokenBoost(rActual)
    if (!best || score > best.score) best = { left_column: L, right_column: rActual, score }
  }

  // Khớp stem: trangThaiVangId ↔ trang_thai_vang_id
  if (!best) {
    for (const lc of leftCols) {
      if (isTechnicalJoinOrFkName(lc.name)) continue
      const L = lc.name
      const stem = stemifyJoinColumn(L)
      if (stem.length < 3) continue
      for (const rc of rightCols) {
        if (isTechnicalJoinOrFkName(rc.name)) continue
        const R = rc.name
        const rstem = stemifyJoinColumn(R)
        if (stem && rstem && stem === rstem) {
          const s = 85 + (/_id$|id$/i.test(L) ? 10 : 0) + tokenBoost(L) + tokenBoost(R) + (/_nk$/i.test(R) ? 10 : 0)
          if (!best || s > best.score) best = { left_column: L, right_column: R, score: s }
        }
      }
    }
  }

  return best
}

/** Dùng trong JoinBuilder (chỉ có danh sách tên cột). */
export function bestJoinPairByNames(
  leftCols: string[],
  rightCols: string[],
  leftTableName?: string,
  rightTableName?: string,
): { left_column: string; right_column: string } | null {
  const fakeL = leftCols.map((n) => ({ name: n, type: '', is_primary: false }) as ColumnInfo)
  const fakeR = rightCols.map((n) => ({ name: n, type: '', is_primary: false }) as ColumnInfo)
  const r = bestColumnJoinPair(fakeL, fakeR, leftTableName, rightTableName)
  return r ? { left_column: r.left_column, right_column: r.right_column } : null
}

/** JOIN theo thứ tự bảng đã chọn: T0—T1, T1—T2, … */
export function buildLinearJoinChain(
  tables: string[],
  columnsByTable: Record<string, ColumnInfo[]>,
): JoinCondition[] {
  if (tables.length < 2) return []
  const joins: JoinCondition[] = []
  for (let i = 1; i < tables.length; i++) {
    const leftT = tables[i - 1]!
    const rightT = tables[i]!
    const pair = bestColumnJoinPair(columnsByTable[leftT] || [], columnsByTable[rightT] || [], leftT, rightT)
    joins.push({
      join_type: 'LEFT',
      left_table: leftT,
      right_table: rightT,
      conditions: pair
        ? [{ type: 'column', left_column: pair.left_column, right_column: pair.right_column }]
        : [],
    })
  }
  return joins
}

/** Gợi ý model dim từ tên cột FK (vd: phongId → dim_cfla_phong). */
export function suggestDimNameForFkColumn(colName: string, dimTables: string[]): string | null {
  if (isTechnicalJoinOrFkName(colName)) return null
  if (!/[a-z0-9]/i.test(colName)) return null
  const raw = colName.replace(/^fk_/i, '').replace(/_id$/i, '').replace(/id$/i, '')
  const norm = raw.replace(/_/g, '').toLowerCase()
  if (norm.length < 2) return null

  let best: { d: string; score: number } | null = null
  for (const d of dimTables) {
    const core = d.replace(/^dim_/i, '').replace(/_/g, '').toLowerCase()
    if (!core) continue
    let score = 0
    if (core === norm) score = 100
    else if (core.includes(norm) || norm.includes(core)) score = 72
    else if (norm.length >= 4 && (core.endsWith(norm) || norm.endsWith(core))) score = 58
    if (score && (!best || score > best.score)) best = { d, score }
  }
  return best && best.score >= 58 ? best.d : null
}

export function pickNkSkFromDimColumns(dimCols: ColumnInfo[]): { nk: string; sk: string } {
  const nk =
    dimCols.find((c) => /_nk$/i.test(c.name))?.name ||
    dimCols.find((c) => /^nk_/i.test(c.name))?.name ||
    dimCols.find((c) => /natural_key/i.test(c.name))?.name ||
    dimCols.find((c) => c.is_primary && !/^sk_/i.test(c.name))?.name ||
    dimCols.find((c) => /id$/i.test(c.name) && !/^sk_/i.test(c.name))?.name ||
    ''
  const sk =
    dimCols.find((c) => /^sk_/i.test(c.name))?.name ||
    dimCols.find((c) => /_sk$/i.test(c.name))?.name ||
    dimCols.find((c) => /surrogate/i.test(c.name))?.name ||
    ''
  return { nk, sk }
}
