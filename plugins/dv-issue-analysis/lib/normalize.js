/**
 * 问题单归一化：字段映射、日期解析、记录整形。
 *
 * 与 `skills/dv-issue-analysis/scripts/issue_tool.py` 的归一化规则保持一致；
 * 插件在线拉取与脚本离线导入产出同一种记录，统计口径才可比。
 */

/** 归一化记录的字段集合。 */
export const FIELDS = [
  'ticket_id', 'source', 'url', 'title', 'description', 'severity', 'priority',
  'status', 'created_at', 'updated_at', 'closed_at', 'reporter', 'owner',
  'module_raw', 'component_raw', 'tags', 'version_raw', 'phase_hint_raw',
  'comments', 'raw_ref',
]

/** 各归一化字段的默认候选列名（本地导出常用中文列名在内）。 */
export const DEFAULT_FIELD_MAP = {
  ticket_id: ['问题编号', '单号', '缺陷编号', 'bug id', 'issue id', 'id', '编号'],
  url: ['链接', 'url', '链接地址', '问题链接'],
  title: ['标题', '问题标题', '标题/摘要', 'summary', 'subject', 'title'],
  description: ['问题描述', '描述', '现象', '问题现象', '复现步骤', 'description',
    'steps to reproduce', '详细描述'],
  severity: ['严重程度', '严重度', '级别', 'severity', '严重性'],
  priority: ['优先级', 'priority', '优先级别'],
  status: ['状态', 'status', '问题状态'],
  created_at: ['创建时间', '发现时间', '提出时间', '提交日期', 'created', 'opened',
    'opened date', 'created at', '登记时间'],
  updated_at: ['更新时间', '最后修改时间', 'updated', 'modified'],
  closed_at: ['关闭时间', '解决时间', 'resolved', 'closed at', '修复日期'],
  reporter: ['报告人', '创建人', '提交人', 'reporter', 'created by', '提出人'],
  owner: ['指派给', '处理人', '负责人', 'assignee', 'owner', '解决人'],
  module_raw: ['模块', '所属模块', '功能模块', '模块名称', 'module', 'component'],
  component_raw: ['组件', '子系统', 'component', '所属子系统'],
  version_raw: ['版本', '影响版本', '修复版本', '发现版本', 'version', 'milestone'],
  phase_hint_raw: ['阶段', '所属阶段', '项目阶段', 'phase'],
  comments: ['评论', '备注', 'comment', 'comments', '处理记录'],
}

/** 在线源的默认字段映射：provider → 归一化字段 → 原始键。 */
export const PROVIDER_FIELD_MAP = {
  jira: {
    ticket_id: 'key', title: 'summary', description: 'description', created_at: 'created',
    updated_at: 'updated', closed_at: 'resolutiondate', reporter: 'reporter',
    owner: 'assignee', module_raw: 'components', version_raw: 'fixVersions',
    priority: 'priority', status: 'status', url: 'url', severity: 'severity',
    phase_hint_raw: 'components', comments: 'comments',
  },
  zentao: {
    ticket_id: 'id', title: 'title', description: 'steps', created_at: 'openedDate',
    updated_at: 'lastEditedDate', closed_at: 'closedDate', reporter: 'openedBy',
    owner: 'assignedTo', module_raw: 'module', version_raw: 'fixedBuild',
    priority: 'pri', status: 'status', url: 'url', severity: 'severity',
    phase_hint_raw: 'branch', comments: 'action',
  },
  gitlab: {
    ticket_id: 'iid', title: 'title', description: 'description', created_at: 'created_at',
    updated_at: 'updated_at', reporter: 'author', owner: 'assignee', module_raw: 'labels',
    version_raw: 'milestone', status: 'state', url: 'web_url', severity: 'severity',
    phase_hint_raw: 'labels', comments: 'notes',
  },
}

/** 全角数字转半角。 */
const FULLWIDTH = '０１２３４５６７８９'

/**
 * 列名归一：去空白、全角转半角、小写、去掉内部空白。
 * @param {unknown} text 原始列名
 * @returns {string} 归一后的列名
 */
export function normalizeKey(text) {
  if (text === undefined || text === null) return ''
  let s = String(text).trim()
  s = s.replace(/[０-９]/g, c => String.fromCharCode(c.charCodeAt(0) - 0xFEE0))
  return s.toLowerCase().replace(/\s+/g, '')
}

/**
 * 解析常见日期写法并转成 ISO 8601。
 * @param {unknown} value 原始日期文本
 * @returns {string|null} ISO 字符串；解析不出返回 null
 */
export function parseDate(value) {
  if (value === undefined || value === null) return null
  let raw = String(value).trim()
  if (!raw) return null
  raw = raw.replace(/[０-９]/g, c => String.fromCharCode(c.charCodeAt(0) - 0xFEE0))
  raw = raw.replace(/^\s*\[[^\]]*\]\s*/, '')
  raw = raw.replace(/\.\d+(Z|[+-]\d{2}:?\d{2})?$/, '')
  raw = raw.replace(/(Z|[+-]\d{2}:?\d{2})$/, '').trim()
  const cn = raw.match(/^(\d{4})年(\d{1,2})月(\d{1,2})日$/)
  if (cn) {
    return isoFrom(Number(cn[1]), Number(cn[2]), Number(cn[3]))
  }
  const m = raw.match(/^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?$/)
  if (!m) return null
  const year = Number(m[1]); const month = Number(m[2]); const day = Number(m[3])
  if (month < 1 || month > 12 || day < 1 || day > 31) return null
  const hour = m[4] ? Number(m[4]) : 0
  const minute = m[5] ? Number(m[5]) : 0
  const second = m[6] ? Number(m[6]) : 0
  if (hour > 23 || minute > 59 || second > 59) return null
  return isoFrom(year, month, day, hour, minute, second)
}

/**
 * 组装 ISO 字符串并校验日历合法性。
 * @param {number} y 年 @param {number} mo 月 @param {number} d 日
 * @param {number} [h=0] 时 @param {number} [mi=0] 分 @param {number} [s=0] 秒
 * @returns {string|null} ISO 字符串；日期不存在返回 null
 */
function isoFrom(y, mo, d, h = 0, mi = 0, s = 0) {
  const probe = new Date(Date.UTC(y, mo - 1, d))
  if (probe.getUTCFullYear() !== y || probe.getUTCMonth() !== mo - 1 || probe.getUTCDate() !== d) {
    return null
  }
  const pad = (n, w = 2) => String(n).padStart(w, '0')
  return `${y}-${pad(mo)}-${pad(d)}T${pad(h)}:${pad(mi)}:${pad(s)}`
}

/**
 * 解析数组字段：优先 JSON 数组，否则按分隔符切分。
 * @param {unknown} value 原始值
 * @returns {string[]} 字符串数组
 */
export function toArray(value) {
  if (value === undefined || value === null) return []
  if (Array.isArray(value)) {
    return value.map(v => (typeof v === 'object' && v !== null ? (v.name ?? v.title ?? '') : String(v)))
      .map(v => String(v).trim()).filter(Boolean)
  }
  const raw = String(value).trim()
  if (!raw) return []
  if (raw.startsWith('[')) {
    try {
      const parsed = JSON.parse(raw)
      if (Array.isArray(parsed)) return toArray(parsed)
    } catch { /* 落到分隔符切分 */ }
  }
  return raw.split(/[;；,，|\n]+/).map(p => p.trim()).filter(Boolean)
}

/**
 * 合并默认映射与用户映射（用户映射优先）。
 * @param {Record<string, unknown>} config 工作区配置
 * @param {string} source 数据源
 * @returns {Record<string, string[]>} 归一化字段 → 候选列名
 */
export function fieldMapFor(config, source) {
  const merged = {}
  for (const [key, names] of Object.entries(DEFAULT_FIELD_MAP)) merged[key] = [...names]
  const user = (config?.field_map ?? {})[source] ?? {}
  for (const [key, names] of Object.entries(user)) {
    const list = Array.isArray(names) ? names.map(String) : [String(names)]
    const seen = new Set(list.map(normalizeKey))
    merged[key] = [...list, ...(merged[key] ?? []).filter(n => !seen.has(normalizeKey(n)))]
  }
  return merged
}

/**
 * 按候选列名顺序取第一个非空值。
 * @param {Record<string, unknown>} row 原始行
 * @param {string[]} candidates 候选列名
 * @returns {string} 取到的值，没有则空串
 */
export function pick(row, candidates) {
  const lookup = new Map()
  for (const [key, value] of Object.entries(row ?? {})) lookup.set(normalizeKey(key), value)
  for (const name of candidates) {
    const key = normalizeKey(name)
    if (lookup.has(key)) {
      const value = lookup.get(key)
      if (value !== undefined && value !== null && String(value).trim()) return String(value).trim()
    }
  }
  return ''
}

/**
 * 把一条原始记录转成归一化记录。
 * @param {Record<string, unknown>} row 原始行
 * @param {string} source 数据源
 * @param {Record<string, string[]>} fieldMap 字段映射
 * @param {string} rawRef 原始记录引用
 * @returns {Record<string, unknown>|null} 归一化记录；缺主键返回 null
 */
export function normalizeRecord(row, source, fieldMap, rawRef) {
  const out = {}
  for (const field of FIELDS) out[field] = ''
  out.source = source
  out.tags = []
  out.comments = []
  for (const [field, candidates] of Object.entries(fieldMap)) {
    if (field === 'tags' || field === 'comments') {
      out[field] = toArray(pick(row, candidates))
    } else if (field in out) {
      out[field] = pick(row, candidates)
    }
  }
  if (!out.ticket_id) return null
  if (source !== 'local') out.ticket_id = `${source}:${out.ticket_id}`
  for (const key of ['created_at', 'updated_at', 'closed_at']) {
    const parsed = parseDate(out[key])
    out[key] = parsed ?? ''
  }
  out.raw_ref = rawRef
  return out
}
