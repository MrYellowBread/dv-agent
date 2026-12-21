/**
 * 标注与校准：标注记录读写、维度取值、分布统计、标签健康度。
 *
 * 指标定义见 `dv-issue-analysis` skill 的 `references/calibration_and_report.md`。
 */

import { cosine } from './similarity.js'

/** 可统计的四个维度与责任归属维度。 */
export const DIMENSIONS = ['module', 'error_type', 'root_cause', 'responsibility', 'phase']

/** 自由文本维度：不适合做分布合并建议与纯度分析。 */
export const FREE_TEXT_DIMENSIONS = ['root_cause']

/** 人工复核的字段集合。 */
export const REVIEW_FIELDS = ['module', 'error_type', 'root_cause', 'responsibility', 'phase']

/**
 * 取一条标注在某个维度上的标签值。
 * @param {object} record 标注记录
 * @param {string} dimension 维度名
 * @returns {string} 标签值；没有则空串
 */
export function labelValue(record, dimension) {
  const review = record?.review?.[dimension]
  if (typeof review === 'string' && review.trim()) return review.trim()
  const model = record?.model?.[dimension]
  if (typeof model === 'string') return model.trim()
  if (model && typeof model === 'object') {
    const nested = model[dimension] ?? model.phase ?? model.label
    if (typeof nested === 'string') return nested.trim()
  }
  return ''
}

/**
 * 取一条标注的置信度。
 * @param {object} record 标注记录
 * @param {string} dimension 维度名
 * @returns {string} high / medium / low / 空串
 */
export function confidenceOf(record, dimension) {
  const conf = record?.model?.confidence ?? {}
  const value = conf[dimension]
  if (typeof value === 'string' && value) return value
  if (dimension === 'phase') return record?.model?.phase?.confidence ?? ''
  return ''
}

/**
 * 新建一条标注记录。
 * @param {string} ticketId 问题单号
 * @param {object} model 模型初判
 * @param {string} [at] 写入时间
 * @returns {object} 标注记录
 */
export function newLabel(ticketId, model, at = new Date().toISOString()) {
  return { ticket_id: ticketId, state: 'model', model, review: {}, at }
}

/**
 * 按维度统计分布。
 * @param {object[]} labels 标注记录
 * @param {string} dimension 维度名
 * @param {object} [options] 选项
 * @param {number} [options.topN=20] Top-N
 * @param {boolean} [options.confirmedOnly=false] 只统计已确认
 * @param {object} [options.filters] 过滤条件（按标注字段精确匹配）
 * @returns {object} 分布结果
 */
export function aggregate(labels, dimension, options = {}) {
  const { topN = 20, confirmedOnly = false, filters = {} } = options
  const counts = new Map()
  let total = 0
  let unknown = 0
  for (const record of labels) {
    if (confirmedOnly && record.state !== 'confirmed') continue
    if (!matchesFilters(record, filters)) continue
    total += 1
    const value = labelValue(record, dimension)
    if (!value) { unknown += 1; continue }
    counts.set(value, (counts.get(value) ?? 0) + 1)
  }
  const sorted = [...counts.entries()].sort((a, b) => b[1] - a[1])
  const top = sorted.slice(0, topN).map(([label, count]) => ({
    label,
    count,
    ratio: total ? Number((count / total).toFixed(4)) : 0,
  }))
  return {
    dimension,
    scope: confirmedOnly ? 'confirmed' : 'all',
    filters,
    total,
    unknown,
    top,
    rest: { label: '其余', count: sorted.slice(topN).reduce((sum, [, count]) => sum + count, 0) },
  }
}

/**
 * 判断一条标注是否命中过滤条件。
 * @param {object} record 标注记录
 * @param {object} filters 过滤条件
 * @returns {boolean} 是否命中
 */
function matchesFilters(record, filters) {
  for (const [key, wanted] of Object.entries(filters ?? {})) {
    if (wanted === undefined || wanted === null || wanted === '') continue
    const actual = labelValue(record, key)
    const wantedList = Array.isArray(wanted) ? wanted : [wanted]
    if (!wantedList.includes(actual)) return false
  }
  return true
}

/**
 * 统计人工改写率。
 * @param {object[]} labels 标注记录
 * @returns {{reviewed: number, changed: number, fields: number, changedFields: number, rate: number|null, byField: object}} 改写率
 */
export function rewriteRate(labels) {
  const reviewed = labels.filter(record => record.state === 'confirmed' || record.state === 'disputed')
  let changed = 0
  let fields = 0
  let changedFields = 0
  const byField = {}
  for (const record of reviewed) {
    const review = record.review ?? {}
    const touched = REVIEW_FIELDS.filter(field => typeof review[field] === 'string' && review[field].trim())
    if (!touched.length) continue
    let recordChanged = false
    for (const field of touched) {
      fields += 1
      const before = labelValue({ model: record.model }, field)
      const after = review[field].trim()
      byField[field] ??= { changed: 0, total: 0 }
      byField[field].total += 1
      if (before !== after) {
        changedFields += 1
        byField[field].changed += 1
        recordChanged = true
      }
    }
    if (recordChanged) changed += 1
  }
  return {
    reviewed: reviewed.length,
    changed,
    fields,
    changedFields,
    rate: fields ? Number((changedFields / fields).toFixed(4)) : null,
    byField,
  }
}

/**
 * 计算某个维度的簇内纯度。
 *
 * 纯度回答的是「同一语义簇内是否给出同一个标签」：先把标注按描述相似度聚簇，
 * 再看每簇里标签众数的占比。簇是语义相近的单，不是标签相同的单——按标签
 * 分组会让纯度恒为 1，失去诊断意义。自由文本维度（根因）不做纯度分析。
 * @param {object[]} labels 标注记录
 * @param {string} dimension 维度名
 * @param {object} [options] 选项
 * @param {number} [options.threshold=0.75] 聚类阈值
 * @param {number} [options.minSamples=2] 计入纯度的最小簇规模
 * @param {Map<string, Map<string, number>>} [options.vectors] 问题单号 → 描述向量；缺省时无法聚簇
 * @returns {{clusters: number, purity: number|null, clustersDetail: object[], reason?: string}} 纯度结果
 */
export function purity(labels, dimension, options = {}) {
  const { threshold = 0.75, minSamples = 2, vectors } = options
  if (FREE_TEXT_DIMENSIONS.includes(dimension)) {
    return { clusters: 0, purity: null, clustersDetail: [], reason: '自由文本维度不做纯度分析' }
  }
  const items = labels
    .map(record => ({ id: record.ticket_id, value: labelValue(record, dimension) }))
    .filter(item => item.value && vectors?.has(item.id))
  if (!vectors) {
    return { clusters: 0, purity: null, clustersDetail: [], reason: '缺少描述向量，无法聚簇' }
  }
  if (items.length < minSamples) {
    return { clusters: 0, purity: null, clustersDetail: [], reason: '样本不足' }
  }

  // 按描述相似度贪心聚簇
  const clusters = []
  for (const item of items) {
    const vector = vectors.get(item.id)
    let placed = false
    for (const cluster of clusters) {
      if (cosine(vector, cluster.vector) >= threshold) {
        cluster.members.push(item)
        placed = true
        break
      }
    }
    if (!placed) clusters.push({ vector, members: [item] })
  }

  const counted = clusters.filter(cluster => cluster.members.length >= minSamples)
  if (!counted.length) {
    return {
      clusters: clusters.length,
      purity: null,
      clustersDetail: [],
      reason: '没有达到最小规模的语义簇',
    }
  }
  let pure = 0
  let members = 0
  const detail = counted.map(cluster => {
    const counts = new Map()
    for (const item of cluster.members) counts.set(item.value, (counts.get(item.value) ?? 0) + 1)
    const [majority, majorityCount] = [...counts.entries()].sort((a, b) => b[1] - a[1])[0]
    pure += majorityCount
    members += cluster.members.length
    return {
      size: cluster.members.length,
      majority,
      majorityCount,
      distinct: counts.size,
      members: cluster.members.map(item => item.id).slice(0, 8),
    }
  })
  return {
    clusters: clusters.length,
    purity: members ? Number((pure / members).toFixed(4)) : null,
    clustersDetail: detail.sort((a, b) => b.size - a.size).slice(0, 10),
  }
}

/**
 * 找出需要人工复核的标注。
 * @param {object[]} labels 标注记录
 * @param {object} [options] 选项
 * @param {string} [options.minConfidence='medium'] 低于该置信度即列入
 * @returns {object[]} 复核清单
 */
export function pendingReview(labels, options = {}) {
  const { minConfidence = 'medium' } = options
  const order = { high: 3, medium: 2, low: 1 }
  const floor = order[minConfidence] ?? 2
  const pending = []
  for (const record of labels) {
    const reasons = []
    for (const dimension of DIMENSIONS) {
      if (dimension === 'responsibility') continue
      const confidence = confidenceOf(record, dimension)
      if (!confidence) { reasons.push(`${dimension}:无置信度`); continue }
      if ((order[confidence] ?? 0) < floor) reasons.push(`${dimension}:低置信(${confidence})`)
    }
    if (record.model?.phase?.conflict) reasons.push('阶段:证据冲突')
    if (!record.model?.evidence?.length) reasons.push('无证据引用')
    if (record.state === 'disputed') reasons.push('人工不认可')
    if (reasons.length) {
      pending.push({
        ticket_id: record.ticket_id,
        reasons,
        current: Object.fromEntries(DIMENSIONS.map(dimension => [dimension, labelValue(record, dimension)])),
      })
    }
  }
  return pending
}

/**
 * 生成标签整改建议。
 * @param {object[]} labels 标注记录
 * @param {string} dimension 维度名
 * @param {object} [options] 选项
 * @param {number} [options.minSamples=3] 低于此样本数的标签不进建议
 * @param {number} [options.clusterThreshold=0.75] 聚类阈值
 * @returns {object[]} 建议列表
 */
/**
 * 生成标签整改建议。
 *
 * 只在样本量足够时才给合并/淘汰建议：样本少时「每个标签只有 1 条」是正常现象，
 * 此时报「可能与其它标签同义」既误导又噪音。达不到阈值就返回空并说明原因。
 * @param {object[]} labels 标注记录
 * @param {string} dimension 维度名
 * @param {object} [options] 选项
 * @param {number} [options.minSamples=3] 低于此样本数的标签不进建议
 * @param {number} [options.clusterThreshold=0.75] 聚类阈值
 * @param {number} [options.minTotal=20] 总标注数低于此值时不产出词表治理建议
 * @param {Map<string, Map<string, number>>} [options.vectors] 问题单号 → 描述向量
 * @returns {object[]} 建议列表
 */
export function suggestions(labels, dimension, options = {}) {
  const { minSamples = 3, clusterThreshold = 0.75, minTotal = 20, vectors } = options
  if (FREE_TEXT_DIMENSIONS.includes(dimension)) {
    // 根因是自由文本，逐条合并/拆分建议没有意义。
    return []
  }
  const stats = aggregate(labels, dimension, { topN: Number.MAX_SAFE_INTEGER })
  if (stats.total < minTotal) return []
  const rewrite = rewriteRate(labels)
  const purityResult = purity(labels, dimension, { threshold: clusterThreshold, vectors })
  const fieldRewrite = rewrite.byField[dimension]
  const fieldRate = fieldRewrite && fieldRewrite.total ? fieldRewrite.changed / fieldRewrite.total : null
  const list = []
  for (const item of stats.top) {
    const entry = { label: item.label, count: item.count, actions: [] }
    if (item.count >= minSamples && fieldRate !== null && fieldRate <= 0.2) {
      entry.actions.push('固化：高样本且改写率低，可作为标准类目')
    } else if (item.count >= minSamples && fieldRate === null) {
      // 没有复核记录时不能断言「改写率低」，但高样本本身足以让它成为候选标准类目。
      entry.actions.push('候选固化：样本充足，尚无复核记录，补一轮人工确认后可固化为标准类目')
    }
    if (item.count < 2) {
      entry.actions.push('合并或淘汰：样本过少，可能与其它标签同义')
    }
    if (fieldRate !== null && fieldRate > 0.5 && item.count >= minSamples) {
      entry.actions.push('拆分：该类目可能混了多种问题')
    }
    if (purityResult.purity !== null && purityResult.purity < 0.6) {
      entry.actions.push('检查词表：整体纯度偏低，语义可能混杂')
    }
    if (entry.actions.length) list.push(entry)
  }
  return list
}
