/**
 * 校准的量级验证：样本充足时给出词表治理建议，样本不足时明确说明原因。
 *
 * 用法：<node> plugins/dv-issue-analysis/test/calibration-scale.mjs
 */
import assert from 'node:assert/strict'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const { aggregate, purity, rewriteRate, suggestions } = await import(
  pathToFileURL(path.join(here, '..', 'lib', 'calibration.js')).href
)
const { ticketVector } = await import(
  pathToFileURL(path.join(here, '..', 'lib', 'similarity.js')).href
)

/**
 * 造一张标注记录。
 * @param {string} id 问题单号
 * @param {object} model 模型初判
 * @param {string} [state='model'] 标注状态
 * @param {object} [review] 人工复核
 * @returns {object} 标注记录
 */
function label(id, model, state = 'model', review = {}) {
  return { ticket_id: id, state, model, review, at: '2024-06-01T00:00:00Z' }
}

const steps = []
const step = (text) => { steps.push(text); console.log(`  ok  ${text}`) }

// ---- 样本不足：不产出词表建议 ----
{
  const labels = ['A', 'B', 'C'].map(id => label(id, { module: `mod_${id}`, error_type: '协议违例' }))
  for (const dimension of ['module', 'error_type']) {
    assert.deepEqual(suggestions(labels, dimension), [],
      `${dimension}: 3 条样本不应产出词表治理建议`)
  }
  step('样本 < 20 条：不产出词表建议')
}

// ---- 样本充足：合成语料验证建议与纯度 ----
{
  const labels = []
  const tickets = []
  for (let i = 0; i < 24; i += 1) {
    const id = `T-${i}`
    // 0~11 是握手类（同一语义簇），12~23 是复位类（另一簇）
    const handshake = i < 12
    tickets.push({
      ticket_id: id,
      title: handshake ? 'AXI 读地址握手失败' : 'UART 复位后状态残留',
      description: handshake
        ? '读事务 valid 先于 ready 拉高后中途撤销，握手不成立'
        : '复位释放后状态机停在中间态，需要二次复位',
      module_raw: handshake ? 'axi_interconnect' : 'uart_ctrl',
      tags: [],
    })
    labels.push(label(id, {
      module: handshake ? 'axi_interconnect' : 'uart_ctrl',
      error_type: handshake ? '协议违例' : '复位后状态异常',
      root_cause: handshake ? '握手保持不足' : '复位域覆盖不全',
      responsibility: '设计',
      phase: { phase: 'integration', confidence: 'high' },
      confidence: { module: 'high', error_type: 'high', root_cause: 'medium', phase: 'high' },
      evidence: ['字段:module_raw'],
    }))
  }
  const vectors = new Map(tickets.map(ticket => [ticket.ticket_id, ticketVector(ticket)]))

  const stats = aggregate(labels, 'module')
  assert.equal(stats.total, 24)
  assert.equal(stats.unknown, 0)

  const purityResult = purity(labels, 'module', { vectors })
  assert.ok(purityResult.purity !== null, '样本充足且有语义簇时应能算出纯度')
  assert.equal(purityResult.purity, 1, '两个语义簇内部标签一致，纯度应为 1')
  assert.ok(purityResult.clustersDetail.length >= 2, '应识别出至少两个语义簇')
  step(`纯度可算：${purityResult.purity}（${purityResult.clustersDetail.length} 个语义簇）`)

  const advice = suggestions(labels, 'module', { vectors })
  assert.ok(advice.length > 0, '24 条样本应产出建议')
  const fixed = advice.find(item => item.label === 'axi_interconnect')
  assert.ok(fixed, '应包含 axi_interconnect 的建议')
  assert.ok(fixed.actions.some(action => action.startsWith('候选固化') || action.startsWith('固化')),
    '12 条样本应给出固化类建议')
  assert.ok(!fixed.actions.some(action => action.startsWith('合并或淘汰')),
    '12 条样本不应建议合并')
  step('样本充足：给出「固化」而非「合并」')

  // 改写率高 → 建议拆分
  const rewritten = labels.map((record, index) => (index < 12
    ? { ...record, state: 'confirmed', review: { error_type: '协议违例（已纠正）', by: 'r' } }
    : record))
  const splitAdvice = suggestions(rewritten, 'error_type', { vectors })
  const rewrite = rewriteRate(rewritten)
  assert.ok(rewrite.rate !== null && rewrite.rate > 0.5, '改写率应超过 0.5')
  assert.ok(splitAdvice.some(item => item.actions.some(action => action.startsWith('拆分'))),
    '改写率高时应建议拆分')
  step(`改写率 ${rewrite.rate}：给出「拆分」建议`)
}

// ---- 自由文本维度：两种量级下都不产出建议 ----
{
  const big = Array.from({ length: 30 }, (_, i) => label(`R-${i}`, {
    root_cause: `第 ${i} 号根因描述文本`,
  }))
  assert.deepEqual(suggestions(big, 'root_cause'), [], '根因是自由文本，任何量级都不做词表建议')
  assert.equal(purity(big, 'root_cause').purity, null)
  step('自由文本维度：不产出建议、不算纯度')
}

console.log(`\n全部 ${steps.length} 步通过`)
