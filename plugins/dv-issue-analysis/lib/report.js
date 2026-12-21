/**
 * 报表生成：分析总览 MD、标注明细 CSV、阶段明细 CSV、校准 MD、latest.json。
 *
 * 结构与口径见 `dv-issue-analysis` skill 的
 * `references/calibration_and_report.md`。
 */

import path from 'node:path'
import { mkdir, writeFile } from 'node:fs/promises'
import {
  DIMENSIONS, FREE_TEXT_DIMENSIONS, aggregate, confidenceOf, labelValue, pendingReview,
  purity, rewriteRate, suggestions,
} from './calibration.js'
import { ticketVector } from './similarity.js'
import { writeCsv, writeJson } from './store.js'

/**
 * 写一个 UTF-8 文本文件（自动建目录）。
 * @param {string} file 绝对路径
 * @param {string} text 文本内容
 * @returns {Promise<void>} 无返回值
 */
async function writeText(file, text) {
  await mkdir(path.dirname(file), { recursive: true })
  await writeFile(file, text, 'utf8')
}

/** 报表里展示的维度顺序与中文标题。 */
const DIMENSION_TITLES = [
  ['module', '模块'],
  ['error_type', '错误类型'],
  ['root_cause', '根因'],
  ['responsibility', '责任归属'],
  ['phase', '阶段'],
]

/** 参与分布统计的维度：自由文本维度只逐单列出，不做占比。 */
const DISTRIBUTED_DIMENSIONS = DIMENSION_TITLES
  .filter(([dimension]) => !FREE_TEXT_DIMENSIONS.includes(dimension))

/** 标注明细 CSV 的列。 */
const LABEL_COLUMNS = [
  'ticket_id', 'module', 'module_source', 'error_type', 'root_cause', 'responsibility',
  'phase', 'phase_time', 'phase_confidence', 'confidence_module', 'confidence_type',
  'confidence_rootcause', 'confidence_phase', 'state', 'evidence', 'review_by', 'review_at',
]

/** 阶段明细 CSV 的列。 */
const PHASE_COLUMNS = [
  'ticket_id', 'phase', 'baseline', 'baseline_at', 'relative_day', 'phase_progress',
  'days_to_milestone', 'confidence', 'conflict', 'candidates', 'evidence',
]

/**
 * 渲染一个 markdown 表格。
 * @param {string[]} headers 表头
 * @param {Array<Array<string|number>>} rows 行
 * @returns {string} 表格文本
 */
function table(headers, rows) {
  const lines = [`| ${headers.join(' | ')} |`, `|${headers.map(() => '---').join('|')}|`]
  for (const row of rows) lines.push(`| ${row.join(' | ')} |`)
  return lines.join('\n')
}

/**
 * 百分比格式化。
 * @param {number} ratio 0~1
 * @returns {string} 百分比文本
 */
function percent(ratio) {
  return `${(ratio * 100).toFixed(1)}%`
}

/**
 * 生成报表文件。
 * @param {object} input 输入
 * @param {object} input.ws 工作区路径（store.workspaceOf 的返回）
 * @param {object[]} input.tickets 归一化问题单
 * @param {object[]} input.labels 标注记录
 * @param {object[]} input.timeline 阶段数组
 * @param {string} [input.day] 日期标签（YYYY-MM-DD）
 * @param {boolean} [input.confirmedOnly] 分布统计只算已确认
 * @returns {Promise<object>} 落盘结果与分布摘要
 */
export async function writeReports(input) {
  const { ws, tickets, labels, timeline } = input
  const day = input.day ?? new Date().toISOString().slice(0, 10)
  const confirmedOnly = input.confirmedOnly === true
  const outDir = ws.reports

  const aggregates = {}
  for (const [dimension] of DIMENSION_TITLES) {
    aggregates[dimension] = aggregate(labels, dimension, { topN: 20, confirmedOnly })
  }
  const rewrite = rewriteRate(labels)
  const pending = pendingReview(labels)
  const confirmedTotal = labels.filter(record => record.state === 'confirmed').length
  const unknownTickets = tickets.filter(ticket => !labels.some(label => label.ticket_id === ticket.ticket_id))
  const vectors = new Map(tickets.map(ticket => [ticket.ticket_id, ticketVector(ticket)]))

  // 标注明细 CSV
  const labelRows = labels.map(record => {
    const model = record.model ?? {}
    const review = record.review ?? {}
    const phase = model.phase ?? {}
    return {
      ticket_id: record.ticket_id,
      module: labelValue(record, 'module'),
      module_source: model.module_source ?? '',
      error_type: labelValue(record, 'error_type'),
      root_cause: labelValue(record, 'root_cause'),
      responsibility: labelValue(record, 'responsibility'),
      phase: labelValue(record, 'phase'),
      phase_time: [phase.relative_day, phase.days_to_milestone].filter(v => v !== null && v !== undefined).join('/'),
      phase_confidence: phase.confidence ?? '',
      confidence_module: confidenceOf(record, 'module'),
      confidence_type: confidenceOf(record, 'error_type'),
      confidence_rootcause: confidenceOf(record, 'root_cause'),
      confidence_phase: confidenceOf(record, 'phase'),
      state: record.state ?? 'model',
      evidence: (model.evidence ?? []).join('|'),
      review_by: review.by ?? '',
      review_at: review.at ?? '',
    }
  })
  const labelsFile = path.join(outDir, `labels_${day}.csv`)
  await writeCsv(labelsFile, labelRows, LABEL_COLUMNS)

  // 阶段明细 CSV
  const phaseRows = labels.map(record => {
    const phase = record.model?.phase ?? {}
    return {
      ticket_id: record.ticket_id,
      phase: phase.phase ?? labelValue(record, 'phase'),
      baseline: phase.baseline ?? 'created_at',
      baseline_at: phase.baseline_at ?? '',
      relative_day: phase.relative_day ?? '',
      phase_progress: phase.phase_progress ?? '',
      days_to_milestone: phase.days_to_milestone ?? '',
      confidence: phase.confidence ?? '',
      conflict: phase.conflict === true ? 'true' : 'false',
      candidates: (phase.candidates ?? []).join('|'),
      evidence: (phase.evidence ?? []).join('|'),
    }
  })
  const phaseFile = path.join(outDir, `phase_${day}.csv`)
  await writeCsv(phaseFile, phaseRows, PHASE_COLUMNS)

  // 分析总览
  const analysisLines = [
    `# 历史问题单分析（${day}）`,
    '',
    '## 1. 范围',
    '',
    `- 问题单总数：${tickets.length}`,
    `- 已标注：${labels.length}`,
    `- 人工已确认（confirmed）：${confirmedTotal}`,
    `- 尚未标注：${unknownTickets.length}${unknownTickets.length ? `（如 ${unknownTickets.slice(0, 5).map(t => t.ticket_id).join('、')}）` : ''}`,
    `- 里程碑时间线：${timeline.length ? `${timeline.length} 个阶段` : '未配置（阶段结论置信度受限）'}`,
    `- 分布统计口径：${confirmedOnly ? '仅 confirmed' : '全部标注'}`,
    '',
    '## 2. 结论摘要',
    '',
  ]
  for (const [dimension, title] of DISTRIBUTED_DIMENSIONS) {
    const top = aggregates[dimension].top.slice(0, 3)
    analysisLines.push(top.length
      ? `- ${title} Top3：${top.map(item => `${item.label} (${item.count})`).join('；')}`
      : `- ${title}：无标注`)
  }
  // 根因是自由文本：摘要给条数与低置信数量，不列 Top3 长句。
  const rootCauseLabels = labels.filter(record => labelValue(record, 'root_cause'))
  const lowCause = labels.filter(record => confidenceOf(record, 'root_cause') === 'low').length
  analysisLines.push(`- 根因：已写 ${rootCauseLabels.length} 条，其中低置信 ${lowCause} 条（逐条见 §3 与标注明细）`)
  analysisLines.push('', '## 3. 四维分布', '')
  for (const [dimension, title] of DISTRIBUTED_DIMENSIONS) {
    const agg = aggregates[dimension]
    analysisLines.push(`### ${title}`, '')
    if (!agg.top.length) {
      analysisLines.push('（无标注）', '')
      continue
    }
    analysisLines.push(table(['标签', '条数', '占比'],
      agg.top.map(item => [item.label, item.count, percent(item.ratio)])), '')
    analysisLines.push(`其余：${agg.rest.count} 条；未标注：${agg.unknown} 条；统计子集：${agg.scope}。`, '')
  }
  // 根因逐单列出：自由文本做占比没有意义。
  analysisLines.push('### 根因（逐单）', '')
  if (!rootCauseLabels.length) {
    analysisLines.push('（无标注）', '')
  } else {
    analysisLines.push(table(['问题单', '责任归属', '根因'],
      rootCauseLabels.map(record => [
        record.ticket_id,
        labelValue(record, 'responsibility') || '-',
        String(labelValue(record, 'root_cause')).replace(/\|/g, '／'),
      ])), '')
  }
  analysisLines.push('## 4. 待复核清单', '')
  if (!pending.length) {
    analysisLines.push('无。', '')
  } else {
    analysisLines.push(`共 ${pending.length} 条待复核：`, '')
    analysisLines.push(table(['问题单', '原因', '当前阶段'],
      pending.slice(0, 30).map(item => [item.ticket_id, item.reasons.join('；'), item.current.phase || '-'])), '')
    if (pending.length > 30) analysisLines.push(`（已截断，完整清单见 latest.json；共 ${pending.length} 条。）`, '')
  }
  analysisLines.push('## 5. 限制说明', '')
  const limits = []
  if (!timeline.length) limits.push('无里程碑时间线：阶段结论只能基于版本号或回归记录推断，置信度不超过 medium。')
  if (rewrite.fields === 0) limits.push('无人工复核记录：改写率不可计算，标签一致性尚无证据。')
  for (const [dimension, title] of DISTRIBUTED_DIMENSIONS) {
    if (aggregates[dimension].unknown > 0) {
      limits.push(`${title}维度有 ${aggregates[dimension].unknown} 条未判定。`)
    }
  }
  if (tickets.length < 20) limits.push(`样本量 ${tickets.length} 条，不足 20 条时不做分布结论，只逐单列标注。`)
  analysisLines.push(...(limits.length ? limits.map(line => `- ${line}`) : ['- 无。']), '')
  const analysisFile = path.join(outDir, `analysis_${day}.md`)
  await writeText(analysisFile, `${analysisLines.join('\n')}\n`)

  // 校准报表
  const calibrationLines = [
    `# 标签校准（${day}）`,
    '',
    '## 全局指标',
    '',
    `- 标注总数：${labels.length}`,
    `- 已确认：${confirmedTotal}`,
    `- 已复核：${rewrite.reviewed}`,
    `- 改写字段数：${rewrite.changedFields} / ${rewrite.fields}`,
    `- 改写率：${rewrite.rate === null ? 'n/a（无人工复核记录）' : percent(rewrite.rate)}`,
    `- 待复核：${pending.length}`,
    '',
    '## 各维度',
    '',
  ]
  for (const [dimension, title] of DIMENSION_TITLES) {
    const stats = aggregates[dimension]
    const purityResult = purity(labels, dimension, { vectors })
    const fieldRewrite = rewrite.byField[dimension]
    const fieldRate = fieldRewrite && fieldRewrite.total
      ? percent(fieldRewrite.changed / fieldRewrite.total)
      : 'n/a'
    calibrationLines.push(`### ${title}`, '')
    calibrationLines.push(table(['指标', '值'], [
      ['样本数', stats.total],
      ['未标注', stats.unknown],
      ['不同标签数', stats.top.length],
      ['簇内纯度', purityResult.purity === null
        ? `n/a（${purityResult.reason ?? '不可计算'}）`
        : purityResult.purity.toFixed(2)],
      ['人工改写率', fieldRate],
    ]), '')
    const advice = suggestions(labels, dimension, { minSamples: 3, vectors })
    const enoughSamples = stats.total >= 20
    if (FREE_TEXT_DIMENSIONS.includes(dimension)) {
      calibrationLines.push('自由文本维度：不做词表合并/拆分建议，逐条核对根因描述即可。')
    } else if (!enoughSamples) {
      calibrationLines.push(`样本量 ${stats.total} 条，不足 20 条：本期不产出词表合并/拆分建议（样本少时逐条计数都是 1，无法判断同义）。`)
    } else if (advice.length) {
      calibrationLines.push('整改建议：', '')
      for (const item of advice) {
        calibrationLines.push(`- \`${item.label}\`（${item.count} 条）：${item.actions.join('；')}`)
      }
    } else {
      calibrationLines.push('无整改建议。')
    }
    calibrationLines.push('')
  }
  const calibrationFile = path.join(outDir, `calibration_${day}.md`)
  await writeText(calibrationFile, `${calibrationLines.join('\n')}\n`)

  // latest.json：供插件面板读取的紧凑快照
  const latest = {
    generated_at: new Date().toISOString(),
    day,
    scope: confirmedOnly ? 'confirmed' : 'all',
    tickets: tickets.length,
    labels: labels.length,
    confirmed: confirmedTotal,
    unlabeled: unknownTickets.length,
    timeline_phases: timeline.length,
    rewrite_rate: rewrite.rate,
    pending_review: pending.length,
    distributions: Object.fromEntries(DISTRIBUTED_DIMENSIONS.map(([dimension]) => [
      dimension,
      aggregates[dimension].top.slice(0, 10).map(item => ({
        label: item.label, count: item.count, ratio: item.ratio,
      })),
    ])),
    pending: pending.slice(0, 50),
    files: {
      analysis: path.basename(analysisFile),
      labels: path.basename(labelsFile),
      phase: path.basename(phaseFile),
      calibration: path.basename(calibrationFile),
    },
  }
  const latestFile = path.join(outDir, 'latest.json')
  await writeJson(latestFile, latest)

  return {
    ok: true,
    out_dir: outDir,
    files: {
      analysis: analysisFile,
      labels: labelsFile,
      phase: phaseFile,
      calibration: calibrationFile,
      latest: latestFile,
    },
    counts: {
      tickets: tickets.length,
      labels: labels.length,
      confirmed: confirmedTotal,
      unlabeled: unknownTickets.length,
      pending_review: pending.length,
    },
    rewrite_rate: rewrite.rate,
    distributions: latest.distributions,
    dimension_order: DIMENSIONS,
  }
}
