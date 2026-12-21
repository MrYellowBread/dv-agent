/**
 * 模型可见工具：九个问题单分析工具。
 *
 * 工具只做机械部分（入库、检索、统计、时间线计算、语料维护），
 * 四维判定由模型读证据后给出。
 */

import path from 'node:path'
import { readFile } from 'node:fs/promises'
import {
  DIMENSIONS, REVIEW_FIELDS, aggregate, confidenceOf, labelValue, newLabel,
  pendingReview, purity, rewriteRate, suggestions,
} from './calibration.js'
import { locatePhase, readTimeline, validateTimeline } from './phase.js'
import { DEFAULT_FIELD_MAP, fieldMapFor, normalizeRecord, parseDate, toArray } from './normalize.js'
import { checkProvider, fetchIssues, writeCache } from './providers.js'
import { writeReports } from './report.js'
import {
  parseCsv, readConfig, readJsonl, readSignals, writeCsv, writeJsonl,
} from './store.js'
import { topSimilar, ticketVector } from './similarity.js'

/** 输出渲染：统一把结构化结果转成一段 JSON 文本。 */
function renderJson(_args, value) {
  return [{ type: 'text', text: JSON.stringify(value, null, 2) }]
}

/**
 * 构造一个工具定义。
 * @param {string} name 工具名
 * @param {string} description 面向模型的描述
 * @param {Record<string, object>} properties 参数属性
 * @param {string[]} required 必填参数
 * @param {(args: object, deps: object) => Promise<object>} execute 执行体
 * @returns {object} 工具定义
 */
function tool(name, description, properties, required, execute) {
  return {
    name,
    description,
    parameters: {
      type: 'object',
      properties,
      required,
      additionalProperties: true,
    },
    output: {
      schema: { type: 'object', properties: {}, additionalProperties: true },
      render: renderJson,
    },
    async execute(args, exec) {
      return execute(args ?? {}, exec)
    },
  }
}

/**
 * 读取一张问题单；找不到时抛错。
 * @param {object[]} tickets 问题单数组
 * @param {string} ticketId 问题单号
 * @returns {object} 问题单记录
 */
function mustFind(tickets, ticketId) {
  const found = tickets.find(ticket => ticket.ticket_id === ticketId)
  if (!found) {
    const known = tickets.slice(0, 8).map(ticket => ticket.ticket_id)
    throw new Error(`未找到问题单 ${ticketId}。已入库 ${tickets.length} 条，例如：${known.join('、')}`)
  }
  return found
}

/**
 * 解析本地导出文件（CSV / JSON / JSONL）。
 * @param {string} file 绝对路径
 * @returns {Promise<{rows: object[], kind: string}>} 行数据
 */
async function readLocalFile(file) {
  const text = await readFile(file, 'utf8')
  const suffix = path.extname(file).toLowerCase()
  if (suffix === '.json') {
    const data = JSON.parse(text)
    if (Array.isArray(data)) return { rows: data, kind: 'json' }
    for (const key of ['issues', 'bugs', 'tickets', 'data', 'items', 'records']) {
      if (Array.isArray(data?.[key])) return { rows: data[key], kind: 'json' }
    }
    throw new Error('JSON 顶层对象里找不到数组字段')
  }
  if (suffix === '.jsonl' || suffix === '.ndjson') {
    const rows = []
    for (const line of text.split(/\r?\n/)) {
      if (line.trim()) rows.push(JSON.parse(line))
    }
    return { rows, kind: 'jsonl' }
  }
  return { rows: parseCsv(text), kind: 'csv' }
}

/**
 * 生成全部工具定义。
 * @param {object} deps 依赖（resolveRoot / ctx）
 * @returns {object[]} 工具定义数组
 */
export function createTools(deps) {
  /**
   * 加载工作区状态。
   * @param {object} exec 工具执行上下文
   * @returns {Promise<object>} 工作区状态
   */
  async function loadWorkspace(exec) {
    const root = await deps.resolveRoot(exec)
    const ws = deps.workspaceOf(root)
    const [config, tickets, labels, signals, timeline] = await Promise.all([
      readConfig(ws),
      readJsonl(ws.files.tickets),
      readJsonl(ws.files.labels),
      readSignals(ws),
      readTimeline(ws.files.timeline),
    ])
    return { root, ws, config, tickets, labels, signals, timeline }
  }

  const tools = []

  tools.push(tool(
    'issue_ingest',
    '把历史问题单导入分析库：本地 CSV/JSON/JSONL 导出或在线问题单系统（jira/zentao/gitlab）。'
    + '返回入库数、跳过数、疑似重复数与字段缺失告警。同一 ticket_id 会被覆盖更新。',
    {
      source: {
        type: 'string',
        enum: ['local', 'jira', 'zentao', 'gitlab'],
        description: '数据来源：local 读本地导出文件，其余为在线系统。',
      },
      paths: {
        type: 'array',
        items: { type: 'string' },
        description: 'local 源的导出文件路径（绝对路径）。source=local 时必填。',
      },
      since: {
        type: 'string',
        description: '增量起点日期（YYYY-MM-DD）。在线源按更新时间过滤，本地源忽略。',
      },
      until: {
        type: 'string',
        description: '增量终点日期（YYYY-MM-DD）。',
      },
      limit: {
        type: 'integer',
        description: '最多导入条数，默认取配置里的 limits.max_ingest。',
      },
    },
    ['source'],
    async (args, exec) => {
      const { ws, config } = await loadWorkspace(exec)
      const source = String(args.source)
      const limit = args.limit ?? config.limits?.max_ingest ?? 5000
      const stats = { source, ingested: 0, updated: 0, skipped: 0, suspected_duplicate: 0 }
      const warnings = []
      let records = []

      if (source === 'local') {
        const paths = Array.isArray(args.paths) ? args.paths : []
        if (!paths.length) throw new Error('source=local 时必须给 paths')
        const fieldMap = fieldMapFor(config, 'local')
        for (const file of paths) {
          const { rows, kind } = await readLocalFile(file)
          for (const row of rows) {
            const record = normalizeRecord(row, 'local', fieldMap, `${path.basename(file)}#${kind}`)
            if (!record) { stats.skipped += 1; continue }
            records.push(record)
          }
        }
      } else {
        const check = checkProvider(source, config)
        if (!check.ok) {
          return { ok: false, source, reason: check.reason, ingested: 0, warnings: [] }
        }
        const fetched = await fetchIssues(source, config, { limit, since: args.since })
        const cacheFile = await writeCache(ws.cache, source, fetched.raw)
        const fieldMap = fieldMapFor(config, source)
        records = fetched.records.map((row, index) => (
          normalizeRecord(row, source, fieldMap, `cache:${source}:${index + 1}`)
        )).filter(Boolean)
        stats.pages = fetched.pages
        stats.cache = cacheFile
      }

      const existing = await readJsonl(ws.files.tickets)
      const byId = new Map(existing.map(ticket => [ticket.ticket_id, ticket]))
      const seenFingerprint = new Map()
      for (const ticket of existing) {
        const fingerprint = `${ticket.title}|${String(ticket.description ?? '').slice(0, 200)}`
        seenFingerprint.set(fingerprint, ticket.ticket_id)
      }
      for (const ticket of records) {
        const fingerprint = `${ticket.title}|${String(ticket.description ?? '').slice(0, 200)}`
        if (seenFingerprint.has(fingerprint) && seenFingerprint.get(fingerprint) !== ticket.ticket_id) {
          ticket.suspected_duplicate_of = seenFingerprint.get(fingerprint)
          stats.suspected_duplicate += 1
        } else {
          seenFingerprint.set(fingerprint, ticket.ticket_id)
        }
        if (byId.has(ticket.ticket_id)) stats.updated += 1
        else stats.ingested += 1
        byId.set(ticket.ticket_id, ticket)
      }
      const merged = [...byId.values()]
      await writeJsonl(ws.files.tickets, merged)

      const missingModule = merged.filter(ticket => !ticket.module_raw).length
      const missingDate = merged.filter(ticket => !ticket.created_at).length
      const missingText = merged.filter(ticket => !ticket.description && !ticket.title).length
      if (missingModule) warnings.push(`module_raw 缺失 ${missingModule}/${merged.length} 条`)
      if (missingDate) warnings.push(`created_at 缺失 ${missingDate}/${merged.length} 条`)
      if (missingText) warnings.push(`标题与描述都为空 ${missingText}/${merged.length} 条`)
      const dates = merged.map(ticket => ticket.created_at).filter(Boolean).sort()
      return {
        ok: true,
        ...stats,
        total: merged.length,
        tickets_file: ws.files.tickets,
        date_range: dates.length ? { from: dates[0], to: dates[dates.length - 1] } : null,
        warnings,
      }
    },
  ))

  tools.push(tool(
    'issue_evidence',
    '读取一条问题单的字段摘要、线索命中（现象关键词及其在原文中的位置）、时间与版本线索，以及原始记录引用。'
    + '判定模块、错误类型与根因前先取这里，结论要引用返回的证据。',
    {
      ticket_id: {
        type: 'string',
        description: '问题单号，例如 jira:PROJ-231 或本地导出的原始单号。',
      },
    },
    ['ticket_id'],
    async (args, exec) => {
      const { ws, tickets, signals, timeline } = await loadWorkspace(exec)
      const ticket = mustFind(tickets, String(args.ticket_id))
      const text = [ticket.title, ticket.description, (ticket.comments ?? []).join('\n')].join('\n')
      const hits = []
      for (const pattern of signals.patterns) {
        const regex = new RegExp(pattern.pattern, 'i')
        const match = regex.exec(text)
        if (!match) continue
        hits.push({
          id: pattern.id,
          clue: pattern.clue,
          matched: match[0],
          offset: match.index,
          field: match.index < (ticket.title ?? '').length ? 'title' : 'description',
        })
      }
      const phaseHint = locatePhase(timeline, ticket.created_at, ticket.version_raw)
      return {
        ticket,
        signals: hits,
        time_clues: {
          created_at: ticket.created_at,
          updated_at: ticket.updated_at,
          closed_at: ticket.closed_at,
          version_raw: ticket.version_raw,
          phase_hint: phaseHint,
        },
        raw_ref: ticket.raw_ref,
        cache_file: ticket.raw_ref ? ws.files.tickets : undefined,
        note: '线索命中只是候选特征，不等于结论；结论必须引用具体字段或原文片段。',
      }
    },
  ))

  tools.push(tool(
    'issue_similar',
    '按描述相似度检索历史问题单，返回它们的四维标签与命中片段。'
    + '优先返回人工已确认（confirmed）的标注，用作类目参考；相似单是类目参考，不是该单自身事实的证据。',
    {
      ticket_id: {
        type: 'string',
        description: '目标问题单号。',
      },
      k: {
        type: 'integer',
        description: '返回条数，默认 5，上限 20。',
      },
    },
    ['ticket_id'],
    async (args, exec) => {
      const { tickets, labels, config } = await loadWorkspace(exec)
      const target = mustFind(tickets, String(args.ticket_id))
      const k = Math.min(args.k ?? 5, 20)
      const minScore = config.similarity?.min_score ?? 0.35
      const byTicket = new Map(labels.map(label => [label.ticket_id, label]))
      const similar = topSimilar(target, tickets, k, minScore).map(hit => {
        const label = byTicket.get(hit.ticket.ticket_id)
        return {
          ticket_id: hit.ticket.ticket_id,
          title: hit.ticket.title,
          score: hit.score,
          module_raw: hit.ticket.module_raw,
          labels: label
            ? Object.fromEntries(DIMENSIONS.map(dimension => [dimension, labelValue(label, dimension)]))
            : null,
          label_state: label?.state ?? 'none',
          confidence: label
            ? Object.fromEntries(DIMENSIONS.map(dimension => [dimension, confidenceOf(label, dimension)]))
            : null,
        }
      })
      return {
        ticket_id: target.ticket_id,
        min_score: minScore,
        confirmed_count: labels.filter(label => label.state === 'confirmed').length,
        similar,
        note: '相似单的标签只作类目参考；不要把相似当成本单的证据。',
      }
    },
  ))

  tools.push(tool(
    'issue_label_write',
    '写入一条问题单的四维标注（模型初判）：模块、错误类型、根因、责任归属、阶段与时间点，'
    + '并记录每个维度的置信度与证据引用。阶段对象可直接用 issue_phase_locate 的结果。',
    {
      ticket_id: { type: 'string', description: '问题单号。' },
      module: { type: 'string', description: '模块名。优先复用已确认语料里的既有模块名。' },
      module_source: {
        type: 'string',
        enum: ['字段', '文本', '推断', '无法判定'],
        description: '模块名的来源。',
      },
      error_type: { type: 'string', description: '错误类型（表现形态，不是根因）。' },
      root_cause: { type: 'string', description: '根因三段式：因为 A，所以 B，所以失败。200 字以内。' },
      responsibility: {
        type: 'string',
        enum: ['设计', '验证', '需求', '工具', '流程', '待定'],
        description: '责任归属。与根因分开写。',
      },
      phase: {
        type: 'object',
        properties: {
          phase: { type: 'string' },
          baseline: { type: 'string' },
          baseline_at: { type: 'string' },
          relative_day: { type: 'integer' },
          phase_progress: { type: 'integer' },
          days_to_milestone: { type: 'integer' },
          confidence: { type: 'string', enum: ['high', 'medium', 'low'] },
          conflict: { type: 'boolean' },
          candidates: { type: 'array', items: { type: 'string' } },
          evidence: { type: 'array', items: { type: 'string' } },
        },
        additionalProperties: true,
        description: '阶段定位结果，通常直接取 issue_phase_locate 的输出。',
      },
      confidence: {
        type: 'object',
        properties: {
          module: { type: 'string', enum: ['high', 'medium', 'low'] },
          error_type: { type: 'string', enum: ['high', 'medium', 'low'] },
          root_cause: { type: 'string', enum: ['high', 'medium', 'low'] },
          phase: { type: 'string', enum: ['high', 'medium', 'low'] },
        },
        additionalProperties: true,
        description: '每个维度独立的置信度，不要合成一个总置信度。',
      },
      evidence: {
        type: 'array',
        items: { type: 'string' },
        description: '证据引用，每条一个可核对来源，如 字段:module_raw=uart、文本:"..."@description:offset 118、相似单:jira:PROJ-231、时间线:timeline.csv#L4。',
      },
    },
    ['ticket_id'],
    async (args, exec) => {
      const { ws, tickets, labels } = await loadWorkspace(exec)
      const ticket = mustFind(tickets, String(args.ticket_id))
      const model = {
        module: args.module ?? '',
        module_source: args.module_source ?? '',
        error_type: args.error_type ?? '',
        root_cause: args.root_cause ?? '',
        responsibility: args.responsibility ?? '',
        phase: args.phase ?? null,
        confidence: args.confidence ?? {},
        evidence: Array.isArray(args.evidence) ? args.evidence : [],
      }
      const missing = []
      if (!model.module) missing.push('module')
      if (!model.error_type) missing.push('error_type')
      if (!model.root_cause) missing.push('root_cause')
      if (!model.phase) missing.push('phase')
      if (!model.evidence.length) missing.push('evidence')
      const index = labels.findIndex(label => label.ticket_id === ticket.ticket_id)
      const record = newLabel(ticket.ticket_id, model)
      if (index >= 0) {
        record.state = labels[index].state === 'confirmed' ? 'confirmed' : 'model'
        record.review = labels[index].review ?? {}
        labels[index] = record
      } else {
        labels.push(record)
      }
      await writeJsonl(ws.files.labels, labels)
      return {
        ok: true,
        ticket_id: ticket.ticket_id,
        state: record.state,
        missing_fields: missing,
        warning: missing.length ? '有维度缺值：无值时应在证据里写明「无法判定 + 原因」。' : '',
        labels_file: ws.files.labels,
        labels_total: labels.length,
      }
    },
  ))

  tools.push(tool(
    'issue_label_confirm',
    '写入人工复核结论：确认或纠正某个问题单的标注。只写改动过的字段，其余字段沿用模型初判。'
    + '确认后的标注会进入相似检索语料，并用于计算人工改写率。',
    {
      ticket_id: { type: 'string', description: '问题单号。' },
      module: { type: 'string', description: '纠正后的模块名。' },
      error_type: { type: 'string', description: '纠正后的错误类型。' },
      root_cause: { type: 'string', description: '纠正后的根因。' },
      responsibility: { type: 'string', description: '纠正后的责任归属。' },
      phase: { type: 'string', description: '纠正后的阶段名。' },
      review_by: { type: 'string', description: '复核人标识。' },
      note: { type: 'string', description: '复核备注。' },
    },
    ['ticket_id'],
    async (args, exec) => {
      const { ws, labels } = await loadWorkspace(exec)
      const index = labels.findIndex(label => label.ticket_id === String(args.ticket_id))
      if (index < 0) throw new Error(`该问题单还没有模型初判，请先写 issue_label_write：${args.ticket_id}`)
      const record = labels[index]
      const before = {}
      const after = {}
      for (const field of REVIEW_FIELDS) {
        const value = args[field]
        if (typeof value !== 'string' || !value.trim()) continue
        before[field] = labelValue({ model: record.model }, field)
        after[field] = value.trim()
      }
      record.review = { ...(record.review ?? {}), ...after, by: args.review_by ?? '', at: new Date().toISOString() }
      if (args.note) record.review.note = String(args.note)
      record.state = 'confirmed'
      labels[index] = record
      await writeJsonl(ws.files.labels, labels)
      const changed = Object.keys(after).filter(field => before[field] !== after[field])
      return {
        ok: true,
        ticket_id: record.ticket_id,
        state: record.state,
        changed_fields: changed,
        unchanged_fields: Object.keys(after).filter(field => !changed.includes(field)),
        confirmed_total: labels.filter(label => label.state === 'confirmed').length,
      }
    },
  ))

  tools.push(tool(
    'issue_phase_locate',
    '按里程碑时间线定位问题单所处的项目阶段与时间点：阶段名、阶段内第几天、距里程碑天数、置信度、证据与冲突候选。'
    + '时间线缺失或无区间命中时返回「未知」，不要自行编阶段。',
    {
      ticket_ids: {
        type: 'array',
        items: { type: 'string' },
        description: '要定位的问题单号列表。省略则定位全部已入库问题单。',
      },
      since: { type: 'string', description: '只定位创建时间在该日期之后的问题单。' },
      until: { type: 'string', description: '只定位创建时间在该日期之前的问题单。' },
    },
    [],
    async (args, exec) => {
      const { tickets, timeline } = await loadWorkspace(exec)
      let targets = tickets
      if (Array.isArray(args.ticket_ids) && args.ticket_ids.length) {
        const wanted = new Set(args.ticket_ids.map(String))
        targets = tickets.filter(ticket => wanted.has(ticket.ticket_id))
      }
      if (args.since) targets = targets.filter(ticket => !ticket.created_at || ticket.created_at >= String(args.since))
      if (args.until) targets = targets.filter(ticket => !ticket.created_at || ticket.created_at <= String(args.until))
      const located = targets.map(ticket => ({
        ticket_id: ticket.ticket_id,
        baseline: 'created_at',
        baseline_at: ticket.created_at,
        version_raw: ticket.version_raw,
        ...locatePhase(timeline, ticket.created_at, ticket.version_raw),
      }))
      const conflicts = located.filter(item => item.conflict).length
      const unknown = located.filter(item => item.phase === '未知').length
      return {
        timeline_phases: timeline.length,
        total: located.length,
        conflicts,
        unknown,
        located: located.slice(0, 200),
        truncated: located.length > 200,
      }
    },
  ))

  tools.push(tool(
    'issue_aggregate',
    '按一个维度统计问题单分布：模块 / 错误类型 / 根因 / 责任归属 / 阶段。'
    + '返回 Top-N、占比、其余条数与统计口径（是否只算人工已确认）。',
    {
      dimension: {
        type: 'string',
        enum: DIMENSIONS,
        description: '统计维度。',
      },
      top_n: { type: 'integer', description: 'Top-N 条数，默认 20。' },
      confirmed_only: {
        type: 'boolean',
        description: '只统计人工已确认的标注，默认 false。',
      },
      filters: {
        type: 'object',
        properties: {
          module: { type: 'string' },
          error_type: { type: 'string' },
          root_cause: { type: 'string' },
          responsibility: { type: 'string' },
          phase: { type: 'string' },
        },
        additionalProperties: true,
        description: '按标注字段精确过滤，值可以是字符串或字符串数组。',
      },
    },
    ['dimension'],
    async (args, exec) => {
      const { labels } = await loadWorkspace(exec)
      const dimension = String(args.dimension)
      const result = aggregate(labels, dimension, {
        topN: args.top_n ?? 20,
        confirmedOnly: args.confirmed_only === true,
        filters: args.filters ?? {},
      })
      return result
    },
  ))

  tools.push(tool(
    'issue_calibration',
    '统计标注健康度：各标签样本数、簇内纯度、人工改写率、待复核清单与整改建议。'
    + '没有人工复核记录时改写率返回 null（不是 0）。',
    {
      dimension: {
        type: 'string',
        enum: DIMENSIONS,
        description: '只看某个维度。省略则对所有维度出指标。',
      },
      min_samples: {
        type: 'integer',
        description: '低于此样本数的标签不进整改建议，默认 3。',
      },
    },
    [],
    async (args, exec) => {
      const { labels, tickets, config } = await loadWorkspace(exec)
      const dimensions = args.dimension ? [String(args.dimension)] : DIMENSIONS
      const threshold = config.similarity?.cluster_threshold ?? 0.75
      const minSamples = args.min_samples ?? 3
      // 描述向量用于按语义聚簇算纯度：簇是「语义相近的单」，不是「标签相同的单」。
      const vectors = new Map(tickets.map(ticket => [ticket.ticket_id, ticketVector(ticket)]))
      const rewrite = rewriteRate(labels)
      const metrics = {}
      for (const dimension of dimensions) {
        const stats = aggregate(labels, dimension, { topN: Number.MAX_SAFE_INTEGER })
        const purityResult = purity(labels, dimension, { threshold, vectors })
        const fieldRewrite = rewrite.byField[dimension]
        metrics[dimension] = {
          samples: stats.total,
          unknown: stats.unknown,
          distinct_labels: stats.top.length,
          purity: purityResult.purity,
          purity_reason: purityResult.reason ?? '',
          rewrite_rate: fieldRewrite && fieldRewrite.total
            ? Number((fieldRewrite.changed / fieldRewrite.total).toFixed(4))
            : null,
          suggestions: suggestions(labels, dimension, { minSamples, clusterThreshold: threshold, vectors }),
        }
      }
      return {
        labels_total: labels.length,
        confirmed_total: labels.filter(label => label.state === 'confirmed').length,
        metrics,
        rewrite_rate: {
          reviewed: rewrite.reviewed,
          changed: rewrite.changed,
          fields: rewrite.fields,
          changed_fields: rewrite.changedFields,
          rate: rewrite.rate,
          note: rewrite.fields ? '' : '无人工复核记录，改写率不可计算',
        },
        pending_review: pendingReview(labels).slice(0, 50),
        pending_review_total: pendingReview(labels).length,
      }
    },
  ))

  tools.push(tool(
    'issue_timeline',
    '读取、写入或校验项目里程碑时间线。时间线是阶段判定的唯一主证据。',
    {
      op: {
        type: 'string',
        enum: ['list', 'set', 'validate'],
        description: 'list 读出；set 整体覆盖写入；validate 校验区间重叠、空档与日期格式。',
      },
      entries: {
        type: 'array',
        items: {
          type: 'object',
          properties: {
            phase: { type: 'string', description: '阶段名，唯一。' },
            start: { type: 'string', description: '开始日期 YYYY-MM-DD。' },
            end: { type: 'string', description: '结束日期 YYYY-MM-DD，可空表示进行中。' },
            milestone: { type: 'string', description: '里程碑名。' },
            versions: { type: 'string', description: '该阶段覆盖的版本号，分号分隔。' },
            note: { type: 'string', description: '备注。' },
          },
          additionalProperties: true,
        },
        description: 'op=set 时给出的阶段列表（整体覆盖）。',
      },
    },
    ['op'],
    async (args, exec) => {
      const { ws, config } = await loadWorkspace(exec)
      const op = String(args.op)
      if (op === 'list') {
        const phases = await readTimeline(ws.files.timeline)
        return { timeline_file: ws.files.timeline, count: phases.length, phases }
      }
      if (op === 'set') {
        if (!Array.isArray(args.entries) || !args.entries.length) {
          throw new Error('op=set 必须给 entries 数组')
        }
        const entries = args.entries.map(entry => ({
          phase: String(entry.phase ?? '').trim(),
          start: (parseDate(entry.start) ?? '').slice(0, 10),
          end: (parseDate(entry.end) ?? '').slice(0, 10),
          milestone: String(entry.milestone ?? '').trim(),
          versions: toArray(entry.versions).join(';'),
          note: String(entry.note ?? '').trim(),
        }))
        const bad = entries.filter(entry => !entry.phase || !entry.start)
        if (bad.length) throw new Error(`阶段缺少 phase 或 start：${JSON.stringify(bad)}`)
        await writeCsv(ws.files.timeline, entries,
          ['phase', 'start', 'end', 'milestone', 'versions', 'note'])
        const written = await readTimeline(ws.files.timeline)
        return {
          ok: true,
          timeline_file: ws.files.timeline,
          count: written.length,
          issues: validateTimeline(written),
        }
      }
      const phases = await readTimeline(ws.files.timeline)
      const issues = validateTimeline(phases)
      return {
        timeline_file: ws.files.timeline,
        count: phases.length,
        issues,
        ok: !Object.values(issues).some(value => (Array.isArray(value) ? value.length : value)),
        hint: '时间线缺失时阶段结论只能是低置信度，不要自行编阶段。',
      }
    },
  ))

  tools.push(tool(
    'issue_reports',
    '把当前标注写成一套可交付报表到 .dv-agent/issues/reports/：分析总览 Markdown、'
    + '标注明细 CSV、阶段明细 CSV、校准报表 Markdown 与 latest.json（供侧边栏面板读取）。'
    + '同时返回四维分布摘要，可直接用于对话结论。',
    {
      day: {
        type: 'string',
        description: '报表日期标签（YYYY-MM-DD），默认今天。同名文件会被覆盖。',
      },
      confirmed_only: {
        type: 'boolean',
        description: '分布统计只算人工已确认的标注，默认 false（全部标注）。',
      },
    },
    [],
    async (args, exec) => {
      const { ws, tickets, labels, timeline } = await loadWorkspace(exec)
      if (!tickets.length) {
        return { ok: false, reason: '还没有入库任何问题单，先跑 issue_ingest。' }
      }
      return writeReports({
        ws,
        tickets,
        labels,
        timeline,
        day: args.day,
        confirmedOnly: args.confirmed_only === true,
      })
    },
  ))

  return tools
}

/** 导出默认字段映射，供文档与调试使用。 */
export { DEFAULT_FIELD_MAP }
