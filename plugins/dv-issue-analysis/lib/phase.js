/**
 * 阶段定位：读时间线、校验时间线、按时间线定位问题单所处阶段。
 *
 * 规则见 `dv-issue-analysis` skill 的 `references/phase_dating.md`。
 */

import { parseDate } from './normalize.js'
import { readCsv } from './store.js'

/**
 * 读时间线并规范化。
 * @param {string} file timeline.csv 绝对路径
 * @returns {Promise<object[]>} 阶段数组
 */
export async function readTimeline(file) {
  const rows = await readCsv(file)
  return rows.map(row => {
    const start = parseDate(row.start ?? '')
    const end = parseDate(row.end ?? '')
    return {
      phase: String(row.phase ?? '').trim(),
      start: start ? start.slice(0, 10) : '',
      end: end ? end.slice(0, 10) : '',
      milestone: String(row.milestone ?? '').trim(),
      versions: String(row.versions ?? '').split(/[;；,，]/).map(v => v.trim()).filter(Boolean),
      note: String(row.note ?? '').trim(),
    }
  })
}

/**
 * 校验时间线：重名、重叠、空档、日期非法。
 * @param {object[]} phases 阶段数组
 * @returns {{duplicate_phase: string[], overlap: object[], gap: object[], bad_date: string[], empty: number}} 校验结果
 */
export function validateTimeline(phases) {
  const issues = { duplicate_phase: [], overlap: [], gap: [], bad_date: [], empty: 0 }
  const counts = new Map()
  for (const phase of phases) {
    if (!phase.phase) { issues.empty += 1; continue }
    counts.set(phase.phase, (counts.get(phase.phase) ?? 0) + 1)
    if (phase.start && !/^\d{4}-\d{2}-\d{2}$/.test(phase.start)) issues.bad_date.push(phase.phase)
    if (phase.end && phase.start && phase.end < phase.start) issues.bad_date.push(`${phase.phase}:end<start`)
  }
  issues.duplicate_phase = [...counts.entries()].filter(([, count]) => count > 1).map(([name]) => name)
  const ordered = phases.filter(p => p.start).sort((a, b) => (a.start < b.start ? -1 : 1))
  for (let i = 0; i + 1 < ordered.length; i += 1) {
    const current = ordered[i]
    const next = ordered[i + 1]
    if (!current.end) continue
    if (next.start <= current.end) {
      issues.overlap.push({ a: current.phase, b: next.phase, a_end: current.end, b_start: next.start })
    } else {
      const gapDays = (Date.parse(`${next.start}T00:00:00Z`) - Date.parse(`${current.end}T00:00:00Z`)) / 86400000
      if (gapDays > 1) {
        issues.gap.push({ a: current.phase, b: next.phase, from: current.end, to: next.start })
      }
    }
  }
  return issues
}

/**
 * 按时间线定位一个时间点所处阶段。
 * @param {object[]} phases 阶段数组
 * @param {string} baselineAt 基准时间（ISO）
 * @param {string} [versionRaw] 版本号原值
 * @returns {object} 定位结果
 */
export function locatePhase(phases, baselineAt, versionRaw = '') {
  if (!baselineAt) {
    return {
      phase: '未知', phase_source: 'none', confidence: 'low', conflict: false,
      candidates: [], evidence: ['无可用基准时间'], relative_day: null,
      phase_progress: null, days_to_milestone: null,
    }
  }
  const day = String(baselineAt).slice(0, 10)
  const matched = phases.filter(p => p.start && p.start <= day && (p.end || '9999-12-31') >= day)
  const versionHit = versionRaw ? phases.find(p => p.versions.includes(versionRaw))?.phase ?? null : null

  if (!matched.length) {
    const evidence = [`timeline:无区间命中(${day})`]
    if (versionHit) {
      return {
        phase: versionHit, phase_source: 'version', confidence: 'medium', conflict: false,
        candidates: [], evidence: [...evidence, `version:${versionRaw}命中${versionHit}`],
        relative_day: null, phase_progress: null, days_to_milestone: null,
      }
    }
    return {
      phase: '未知', phase_source: 'none', confidence: 'low', conflict: false,
      candidates: [], evidence, relative_day: null, phase_progress: null, days_to_milestone: null,
    }
  }

  const sorted = [...matched].sort((a, b) => (a.start < b.start ? 1 : -1))
  const chosen = sorted[0]
  const conflict = matched.length > 1 || (versionHit !== null && versionHit !== chosen.phase)
  const candidates = [...new Set([...matched.map(p => p.phase), ...(versionHit ? [versionHit] : [])])]
  const confidence = conflict ? 'low' : (versionHit ? 'high' : 'medium')
  const evidence = [`timeline:${chosen.start}..${chosen.end || '进行中'}`]
  if (versionHit) evidence.push(`version:${versionRaw}命中${versionHit}`)

  const result = {
    phase: chosen.phase,
    phase_source: 'timeline',
    confidence,
    conflict,
    candidates: conflict ? candidates : [],
    evidence,
    relative_day: null,
    phase_progress: null,
    days_to_milestone: null,
  }
  if (chosen.start) {
    const startMs = Date.parse(`${chosen.start}T00:00:00Z`)
    const baseMs = Date.parse(`${day}T00:00:00Z`)
    result.relative_day = Math.round((baseMs - startMs) / 86400000) + 1
    if (chosen.end) {
      const endMs = Date.parse(`${chosen.end}T00:00:00Z`)
      const span = Math.max(1, Math.round((endMs - startMs) / 86400000))
      result.phase_progress = Math.min(100, Math.max(0, Math.round((baseMs - startMs) / 86400000 / span * 100)))
      result.days_to_milestone = Math.round((endMs - baseMs) / 86400000)
    }
  }
  return result
}
