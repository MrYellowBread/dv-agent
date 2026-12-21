/**
 * 插件 Host 工具的端到端验证：在临时工作区里走完
 * ingest → evidence → similar → label_write → phase_locate → aggregate
 * → calibration → timeline → reports 全链路。
 *
 * 用法：<node> plugins/dv-issue-analysis/test/smoke.mjs
 */
import assert from 'node:assert/strict'
import { mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const { createTools } = await import(pathToFileURL(path.join(here, '..', 'lib', 'tools.js')).href)
const { workspaceOf } = await import(pathToFileURL(path.join(here, '..', 'lib', 'store.js')).href)

const root = await mkdtemp(path.join(tmpdir(), 'dv-issue-smoke-'))
const ws = workspaceOf(root)
await mkdir(ws.dir, { recursive: true })

const CSV = [
  '问题编号,标题,问题描述,所属模块,创建时间,严重程度,状态,指派给,版本',
  'BUG-1,读地址握手失败,读地址时 valid 先于 ready 拉高，握手不成立,axi_interconnect,2024/03/14,高,open,张三,v1.0',
  'BUG-2,复位后状态残留,UART 复位后状态机停在中间态,uart_ctrl,2024年3月20日,中,closed,李四,v1.0',
  'BUG-3,跨时钟域数据偶发错误,异步 FIFO 在时钟比 3:2 时偶尔丢一次写,cdc_bridge,2024/04/10,高,open,王五,v1.2',
].join('\n')
const csvFile = path.join(root, 'issues.csv')
await writeFile(csvFile, `${CSV}\n`, 'utf8')

const tools = createTools({
  resolveRoot: async () => root,
  workspaceOf,
})
const byName = new Map(tools.map(definition => [definition.name, definition]))

/**
 * 调用一个工具并返回其结构化结果。
 * @param {string} name 工具名
 * @param {object} args 参数
 * @returns {Promise<object>} 工具返回值
 */
async function call(name, args) {
  const definition = byName.get(name)
  assert.ok(definition, `缺少工具 ${name}`)
  return definition.execute(args, { name, args })
}

const results = []
function step(label) {
  results.push(label)
  console.log(`  ok  ${label}`)
}

// 1. 时间线
await call('issue_timeline', {
  op: 'set',
  entries: [
    { phase: 'design', start: '2023-11-16', end: '2024-01-20', versions: 'v0.5' },
    { phase: 'integration', start: '2024-01-21', end: '2024-03-31', versions: 'v1.0' },
    { phase: 'regression', start: '2024-04-01', end: '2024-05-31', versions: 'v1.2' },
  ],
})
const listed = await call('issue_timeline', { op: 'list' })
assert.equal(listed.count, 3)
step('issue_timeline set/list')

const validated = await call('issue_timeline', { op: 'validate' })
assert.equal(validated.ok, true, JSON.stringify(validated.issues))
step('issue_timeline validate')

// 2. 入库
const ingested = await call('issue_ingest', { source: 'local', paths: [csvFile] })
assert.equal(ingested.ingested, 3)
assert.equal(ingested.total, 3)
step(`issue_ingest local (${ingested.ingested} 条)`)

// 3. 证据
const evidence = await call('issue_evidence', { ticket_id: 'BUG-1' })
assert.equal(evidence.ticket.module_raw, 'axi_interconnect')
assert.ok(evidence.signals.length >= 1, '应命中握手线索')
assert.ok(evidence.signals.some(hit => hit.id === 'handshake'))
step(`issue_evidence (${evidence.signals.length} 条线索)`)

// 4. 相似检索（语料为空时也不报错）
const similarEmpty = await call('issue_similar', { ticket_id: 'BUG-1' })
assert.equal(similarEmpty.similar.length, 0)
step('issue_similar（空语料）')

// 5. 逐单标注
for (const [id, label] of Object.entries({
  'BUG-1': { module: 'axi_interconnect', error_type: '协议违例', root_cause: '握手保持不足', phase: 'integration' },
  'BUG-2': { module: 'uart_ctrl', error_type: '复位后状态异常', root_cause: '复位域覆盖不全', phase: 'integration' },
  'BUG-3': { module: 'cdc_bridge', error_type: '数据丢失', root_cause: '异步 FIFO 指针同步缺失', phase: 'regression' },
})) {
  const located = await call('issue_phase_locate', { ticket_ids: [id] })
  const phase = located.located[0]
  assert.notEqual(phase.phase, '未知', `${id} 应能定位阶段`)
  const written = await call('issue_label_write', {
    ticket_id: id,
    module: label.module,
    module_source: '字段',
    error_type: label.error_type,
    root_cause: label.root_cause,
    responsibility: '设计',
    phase,
    confidence: { module: 'high', error_type: 'medium', root_cause: 'low', phase: phase.confidence },
    evidence: [`字段:module_raw=${label.module}`, `时间线:${phase.evidence?.[0] ?? 'unknown'}`],
  })
  assert.deepEqual(written.missing_fields, [], `${id} 不应缺字段`)
}
step('issue_label_write ×3')

// 6. 相似检索（有语料后）
const similar = await call('issue_similar', { ticket_id: 'BUG-2', k: 3 })
assert.ok(Array.isArray(similar.similar))
step(`issue_similar（${similar.similar.length} 条候选）`)

// 7. 阶段定位
const phases = await call('issue_phase_locate', {})
assert.equal(phases.total, 3)
assert.equal(phases.unknown, 0, JSON.stringify(phases.located))
step(`issue_phase_locate (${phases.total} 条, 冲突 ${phases.conflicts})`)

// 8. 统计
const byModule = await call('issue_aggregate', { dimension: 'module' })
assert.equal(byModule.total, 3)
assert.equal(byModule.top.length, 3)
step('issue_aggregate module')

const byPhase = await call('issue_aggregate', { dimension: 'phase' })
assert.ok(byPhase.top.some(item => item.label === 'integration'))
step('issue_aggregate phase')

// 9. 人工确认
const confirmed = await call('issue_label_confirm', {
  ticket_id: 'BUG-1',
  error_type: '握手协议违例',
  review_by: 'reviewer',
  note: '类型措辞统一',
})
assert.ok(confirmed.changed_fields.includes('error_type'))
assert.equal(confirmed.state, 'confirmed')
step('issue_label_confirm')

// 10. 校准
const calibration = await call('issue_calibration', {})
assert.equal(calibration.labels_total, 3)
assert.equal(calibration.confirmed_total, 1)
assert.ok(calibration.rewrite_rate.rate !== null, '确认后应能计算改写率')
// 根因是自由文本：不做词表建议，且纯度应说明不可计算的原因
assert.deepEqual(calibration.metrics.root_cause.suggestions, [],
  '自由文本维度不应产出合并/拆分建议')
assert.match(calibration.metrics.root_cause.purity_reason, /自由文本/)
// 阶段维度样本不足 2 条的语义簇时，纯度必须给出原因而不是假装 1.0
if (calibration.metrics.phase.purity === null) {
  assert.ok(calibration.metrics.phase.purity_reason.length > 0,
    '纯度为 null 时必须说明原因')
} else {
  assert.ok(calibration.metrics.phase.purity <= 1)
}
step(`issue_calibration (改写率 ${calibration.rewrite_rate.rate})`)

// 11. 报表
const reports = await call('issue_reports', { day: '2024-06-01' })
assert.equal(reports.counts.tickets, 3)
assert.equal(reports.counts.confirmed, 1)
for (const file of Object.values(reports.files)) {
  const text = await readFile(file, 'utf8')
  assert.ok(text.length > 0, `${file} 不应为空`)
}
const latest = JSON.parse(await readFile(reports.files.latest, 'utf8'))
assert.equal(latest.tickets, 3)
assert.ok(latest.distributions.module.length === 3)
step('issue_reports')

// 12. 未配置凭据的在线源应给出可执行提示而不抛错
const noCreds = await call('issue_ingest', { source: 'jira' })
assert.equal(noCreds.ok, false)
assert.match(noCreds.reason, /base_url|凭据/)
step('issue_ingest jira 无配置 → 明确提示')

// 13. 未找到问题单应给出可执行错误
await assert.rejects(
  () => call('issue_evidence', { ticket_id: 'NOT-EXIST' }),
  /未找到问题单/,
)
step('issue_evidence 未找到 → 可读错误')

await rm(root, { recursive: true, force: true })
console.log(`\n全部 ${results.length} 步通过`)
