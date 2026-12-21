/**
 * 相似度与聚类：描述文本的余弦相似度、Top-K 检索、贪心聚类。
 *
 * 分词兼顾中英文：拉丁词按词切分，中文按二元组切分，
 * 这样「读地址握手失败」与「地址握手失败」仍有较高重合度。
 */

/**
 * 把文本切成词元集合。
 * @param {string} text 输入文本
 * @returns {string[]} 词元数组
 */
export function tokenize(text) {
  const raw = String(text ?? '').toLowerCase()
  const tokens = []
  for (const match of raw.matchAll(/[a-z0-9_]{2,}/g)) tokens.push(match[0])
  const cjk = raw.replace(/[^一-鿿]+/g, ' ')
  for (const run of cjk.split(/\s+/)) {
    if (!run) continue
    if (run.length === 1) { tokens.push(run); continue }
    for (let i = 0; i + 1 < run.length; i += 1) tokens.push(run.slice(i, i + 2))
  }
  return tokens
}

/**
 * 把词元数组转成词频向量。
 * @param {string[]} tokens 词元数组
 * @returns {Map<string, number>} 词频向量
 */
export function vectorOf(tokens) {
  const vector = new Map()
  for (const token of tokens) vector.set(token, (vector.get(token) ?? 0) + 1)
  return vector
}

/**
 * 两向量的余弦相似度。
 * @param {Map<string, number>} a 向量 A
 * @param {Map<string, number>} b 向量 B
 * @returns {number} 0~1 的相似度
 */
export function cosine(a, b) {
  if (a.size === 0 || b.size === 0) return 0
  let dot = 0
  for (const [key, value] of a) {
    const other = b.get(key)
    if (other) dot += value * other
  }
  if (dot === 0) return 0
  const normA = Math.sqrt([...a.values()].reduce((sum, v) => sum + v * v, 0))
  const normB = Math.sqrt([...b.values()].reduce((sum, v) => sum + v * v, 0))
  return dot / (normA * normB)
}

/**
 * 计算问题单的检索向量。
 * @param {object} ticket 归一化问题单
 * @returns {Map<string, number>} 词频向量
 */
export function ticketVector(ticket) {
  const text = [ticket.title, ticket.description, ticket.module_raw, (ticket.tags ?? []).join(' ')]
    .filter(Boolean).join(' ')
  return vectorOf(tokenize(text))
}

/**
 * 在候选集合里检索与目标最相似的问题单。
 * @param {object} target 目标问题单
 * @param {object[]} pool 候选集合
 * @param {number} k 返回条数
 * @param {number} minScore 最低相似度
 * @returns {{ticket: object, score: number}[]} 相似单列表
 */
export function topSimilar(target, pool, k = 5, minScore = 0.35) {
  const targetVector = ticketVector(target)
  const scored = []
  for (const candidate of pool) {
    if (candidate.ticket_id === target.ticket_id) continue
    const score = cosine(targetVector, ticketVector(candidate))
    if (score >= minScore) scored.push({ ticket: candidate, score: Number(score.toFixed(4)) })
  }
  scored.sort((a, b) => b.score - a.score)
  return scored.slice(0, k)
}

/**
 * 贪心聚类：相似度达到阈值的归入同一簇。
 * @param {object[]} items 待聚类项，每项含 `id` 与 `vector`
 * @param {number} threshold 相似度阈值
 * @returns {{id: string, members: string[]}[]} 簇列表
 */
export function cluster(items, threshold = 0.75) {
  const clusters = []
  for (const item of items) {
    let placed = false
    for (const cluster of clusters) {
      const head = items.find(candidate => candidate.id === cluster.id)
      if (!head) continue
      if (cosine(item.vector, head.vector) >= threshold) {
        cluster.members.push(item.id)
        placed = true
        break
      }
    }
    if (!placed) clusters.push({ id: item.id, members: [item.id] })
  }
  return clusters
}

/**
 * 找出包含两段文本的公共片段（用于命中证据）。
 * @param {string} haystack 目标文本
 * @param {string} needle 片段
 * @returns {number} 起始偏移；未找到返回 -1
 */
export function locateFragment(haystack, needle) {
  const text = String(haystack ?? '')
  const key = String(needle ?? '').trim()
  if (!key) return -1
  return text.indexOf(key)
}
