/**
 * 工作区存储：解析 `.dv-agent/issues/` 目录，读写 JSONL / CSV / JSON。
 *
 * 目录约定见 `dv-shared` skill 的 `references/workspace_layout.md`。
 * 插件不改动用户项目结构，只在自己的 `.dv-agent/issues/` 下读写。
 */

import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { existsSync } from 'node:fs'
import path from 'node:path'

/** `.dv-agent/issues/` 下的固定文件名。 */
export const FILES = {
  config: 'config.json',
  tickets: 'tickets.jsonl',
  labels: 'labels.jsonl',
  timeline: 'timeline.csv',
  signals: 'signals.json',
}

/**
 * 解析问题单工作区路径集合。
 * @param {string} root 项目根目录（绝对路径）
 * @returns {{root: string, dir: string, files: Record<string, string>, reports: string, cache: string}} 路径集合
 */
export function workspaceOf(root) {
  const dir = path.join(root, '.dv-agent', 'issues')
  return {
    root,
    dir,
    files: {
      config: path.join(dir, FILES.config),
      tickets: path.join(dir, FILES.tickets),
      labels: path.join(dir, FILES.labels),
      timeline: path.join(dir, FILES.timeline),
      signals: path.join(dir, FILES.signals),
    },
    reports: path.join(dir, 'reports'),
    cache: path.join(dir, 'cache'),
  }
}

/**
 * 读一个 JSON 文件；不存在或损坏时返回默认值。
 * @param {string} file 绝对路径
 * @param {unknown} fallback 默认值
 * @returns {Promise<unknown>} 解析结果
 */
export async function readJson(file, fallback = null) {
  try {
    return JSON.parse(await readFile(file, 'utf8'))
  } catch {
    return fallback
  }
}

/**
 * 写一个 JSON 文件（UTF-8、两空格缩进）。
 * @param {string} file 绝对路径
 * @param {unknown} value 待写内容
 * @returns {Promise<void>} 无返回值
 */
export async function writeJson(file, value) {
  await mkdir(path.dirname(file), { recursive: true })
  await writeFile(file, `${JSON.stringify(value, null, 2)}\n`, 'utf8')
}

/**
 * 读 JSONL 文件；不存在返回空数组。
 * @param {string} file 绝对路径
 * @returns {Promise<object[]>} 记录数组
 */
export async function readJsonl(file) {
  let text
  try {
    text = await readFile(file, 'utf8')
  } catch {
    return []
  }
  const rows = []
  for (const line of text.split(/\r?\n/)) {
    const trimmed = line.trim()
    if (!trimmed) continue
    try {
      rows.push(JSON.parse(trimmed))
    } catch { /* 跳过坏行，不让一条坏数据毁掉整批 */ }
  }
  return rows
}

/**
 * 写 JSONL 文件（每行一个 JSON）。
 * @param {string} file 绝对路径
 * @param {object[]} rows 记录数组
 * @returns {Promise<void>} 无返回值
 */
export async function writeJsonl(file, rows) {
  await mkdir(path.dirname(file), { recursive: true })
  const body = rows.map(row => JSON.stringify(row)).join('\n')
  await writeFile(file, rows.length ? `${body}\n` : '', 'utf8')
}

/**
 * 解析 CSV 文本为行对象数组。
 * @param {string} text CSV 文本
 * @returns {object[]} 行对象数组
 */
export function parseCsv(text) {
  const rows = []
  let field = ''
  let row = []
  let quoted = false
  const lines = text.split(/\r?\n/)
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i]
    if (!quoted && line.trim() === '') continue
    for (let c = 0; c < line.length; c += 1) {
      const ch = line[c]
      if (quoted) {
        if (ch === '"') {
          if (line[c + 1] === '"') { field += '"'; c += 1 } else { quoted = false }
        } else { field += ch }
      } else if (ch === '"') {
        quoted = true
      } else if (ch === ',') {
        row.push(field); field = ''
      } else {
        field += ch
      }
    }
    if (quoted) { field += '\n'; continue }  // 折行的引号字段
    row.push(field)
    rows.push(row)
    field = ''
    row = []
  }
  if (field.length || row.length) { row.push(field); rows.push(row) }
  if (!rows.length) return []
  const header = rows[0].map(h => h.trim())
  return rows.slice(1)
    .filter(cells => cells.some(cell => String(cell).trim()))
    .map(cells => Object.fromEntries(header.map((name, index) => [name, cells[index] ?? ''])))
}

/**
 * 读 CSV 文件；不存在返回空数组。
 * @param {string} file 绝对路径
 * @returns {Promise<object[]>} 行对象数组
 */
export async function readCsv(file) {
  try {
    return parseCsv(await readFile(file, 'utf8'))
  } catch {
    return []
  }
}

/**
 * 把行对象数组写成 CSV 文本。
 * @param {object[]} rows 行对象数组
 * @param {string[]} columns 列名（缺省用首行的键）
 * @returns {string} CSV 文本
 */
export function toCsv(rows, columns) {
  const cols = columns ?? Object.keys(rows[0] ?? {})
  const escape = (value) => {
    const text = value === undefined || value === null ? '' : String(value)
    return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text
  }
  const lines = [cols.map(escape).join(',')]
  for (const row of rows) lines.push(cols.map(col => escape(row[col])).join(','))
  return `${lines.join('\n')}\n`
}

/**
 * 写 CSV 文件。
 * @param {string} file 绝对路径
 * @param {object[]} rows 行对象数组
 * @param {string[]} [columns] 列名
 * @returns {Promise<void>} 无返回值
 */
export async function writeCsv(file, rows, columns) {
  await mkdir(path.dirname(file), { recursive: true })
  await writeFile(file, toCsv(rows, columns), 'utf8')
}

/**
 * 读工作区配置；缺失时返回默认配置。
 * @param {ReturnType<typeof workspaceOf>} ws 工作区路径
 * @returns {Promise<object>} 配置对象
 */
export async function readConfig(ws) {
  const config = await readJson(ws.files.config, null)
  return {
    provider: 'local',
    jira: {},
    zentao: {},
    gitlab: {},
    field_map: {},
    similarity: { min_score: 0.35, cluster_threshold: 0.75 },
    limits: { max_ingest: 5000, max_page_size: 100 },
    ...(config ?? {}),
  }
}

/**
 * 读线索表；缺失时返回默认线索。
 * @param {ReturnType<typeof workspaceOf>} ws 工作区路径
 * @returns {Promise<{patterns: {id: string, pattern: string, clue: string}[]}>} 线索表
 */
export async function readSignals(ws) {
  const signals = await readJson(ws.files.signals, null)
  if (signals && Array.isArray(signals.patterns)) return signals
  return { patterns: DEFAULT_SIGNALS }
}

/** 默认线索表：现象关键词 → 语义线索。 */
export const DEFAULT_SIGNALS = [
  { id: 'handshake', pattern: 'valid|ready|握手|handshake', clue: '握手不成立或保持不足' },
  { id: 'reset', pattern: '复位|reset|上电|初始化', clue: '复位与初始化相关' },
  { id: 'x_value', pattern: '\\bX\\b|未知态|unknown|不确定', clue: '存在未知态或 X 传播' },
  { id: 'cdc', pattern: '跨时钟|异步|CDC|亚稳态|同步器', clue: '跨时钟域相关' },
  { id: 'deadlock', pattern: '死锁|挂死|卡住|超时|deadlock|hang', clue: '死锁或超时挂死' },
  { id: 'width', pattern: '位宽|截断|溢出|对齐|字节错位', clue: '位宽或数据对齐问题' },
  { id: 'timing', pattern: '时序违例|setup|hold|建立|保持时间', clue: '时序违例相关' },
  { id: 'coverage', pattern: '覆盖率|覆盖点|未覆盖', clue: '覆盖率缺口' },
  { id: 'false_alarm', pattern: '误报|假阳性|checker|scoreboard', clue: '检查器或参考模型相关' },
  { id: 'protocol', pattern: '协议|字段错位|响应|应答', clue: '协议字段或响应不符' },
  { id: 'resource', pattern: '死锁|资源|溢出|越界|buffer', clue: '资源或边界处理相关' },
  { id: 'integration', pattern: '集成|连线|漏接|例化|端口', clue: '集成或例化遗漏' },
]

/**
 * 判断文件是否存在。
 * @param {string} file 绝对路径
 * @returns {boolean} 是否存在
 */
export function fileExists(file) {
  return existsSync(file)
}
