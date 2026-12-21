/**
 * 在线问题单源适配器：禅道 / Jira / GitLab Issues。
 *
 * 三者共用同一归一化管线：拉取 → 缓存原始响应 → 字段抽取 → 归一化记录。
 * 凭据只从环境变量读，任何返回值、日志、缓存文件都不写凭据。
 */

import { mkdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { parseDate, toArray } from './normalize.js'

/** 各 provider 的凭据环境变量名（按顺序取第一个存在的）。 */
export const TOKEN_ENV = {
  jira: ['DSH_ISSUE_JIRA_TOKEN', 'DSH_ISSUE_TOKEN'],
  zentao: ['DSH_ISSUE_ZENTAO_TOKEN', 'DSH_ISSUE_TOKEN'],
  gitlab: ['DSH_ISSUE_GITLAB_TOKEN', 'DSH_ISSUE_TOKEN'],
}

/**
 * 从环境变量读取凭据。
 * @param {string} provider provider 名
 * @returns {string} 凭据；未配置返回空串
 */
export function readToken(provider) {
  for (const name of TOKEN_ENV[provider] ?? []) {
    const value = process.env[name]
    if (value && value.trim()) return value.trim()
  }
  return ''
}

/**
 * 去掉 Atlassian Document Format 包装，取纯文本。
 * @param {unknown} value ADF 节点或字符串
 * @returns {string} 纯文本
 */
export function adfToText(value) {
  if (value === undefined || value === null) return ''
  if (typeof value === 'string') return value
  if (Array.isArray(value)) return value.map(adfToText).filter(Boolean).join('\n')
  if (typeof value === 'object') {
    const node = value
    if (typeof node.text === 'string') return node.text
    if (Array.isArray(node.content)) return node.content.map(adfToText).filter(Boolean).join('\n')
    if (typeof node.value === 'string') return node.value
  }
  return ''
}

/**
 * 判断某个 provider 是否配置齐全（base_url 与凭据）。
 * @param {string} provider provider 名
 * @param {object} config 工作区配置
 * @returns {{ok: boolean, reason: string}} 检查结果
 */
export function checkProvider(provider, config) {
  const settings = config?.[provider] ?? {}
  if (!settings.base_url) return { ok: false, reason: `未配置 ${provider}.base_url` }
  if (!readToken(provider)) {
    return { ok: false, reason: `未配置凭据环境变量 ${(TOKEN_ENV[provider] ?? []).join(' 或 ')}` }
  }
  return { ok: true, reason: '' }
}

/**
 * 带超时的 fetch。
 * @param {string} url 请求地址
 * @param {object} options fetch 选项
 * @returns {Promise<Response>} 响应
 */
async function fetchWithTimeout(url, options = {}) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), options.timeoutMs ?? 30000)
  try {
    return await fetch(url, { ...options, signal: controller.signal })
  } finally {
    clearTimeout(timer)
  }
}

/**
 * 拉取 Jira 问题单。
 * @param {object} config 工作区配置
 * @param {object} options 选项
 * @param {number} [options.limit] 最多拉取条数
 * @param {string} [options.since] 增量起点（ISO）
 * @returns {Promise<{records: object[], raw: object, pages: number}>} 拉取结果
 */
export async function fetchJira(config, options = {}) {
  const settings = config.jira ?? {}
  const token = readToken('jira')
  const base = String(settings.base_url).replace(/\/+$/, '')
  const limit = Math.min(options.limit ?? settings.limit ?? 200, settings.max ?? 1000)
  const pageSize = Math.min(settings.page_size ?? 50, 100)
  const fields = 'summary,description,created,updated,resolutiondate,reporter,assignee,components,fixVersions,priority,status,labels,severity,issuetype'
  let jql = settings.jql ?? 'ORDER BY created DESC'
  if (options.since) jql = `${jql} AND updated >= "${options.since.slice(0, 10)}"`
  const records = []
  const raw = { issues: [] }
  let pages = 0
  for (let start = 0; start < limit; start += pageSize) {
    const url = `${base}/rest/api/3/search?jql=${encodeURIComponent(jql)}&startAt=${start}&maxResults=${pageSize}&fields=${fields}`
    const response = await fetchWithTimeout(url, {
      headers: { Authorization: `Bearer ${token}`, Accept: 'application/json' },
    })
    if (!response.ok) {
      throw new Error(`Jira 拉取失败 HTTP ${response.status}: ${await response.text()}`)
    }
    const page = await response.json()
    const issues = page.issues ?? []
    raw.issues.push(...issues)
    records.push(...issues.map(toJiraRecord))
    pages += 1
    if (!issues.length || issues.length < pageSize) break
  }
  return { records: records.slice(0, limit), raw, pages }
}

/**
 * 把一条 Jira issue 转成归一化记录。
 * @param {object} issue Jira issue
 * @returns {object} 归一化记录
 */
function toJiraRecord(issue) {
  const fields = issue.fields ?? {}
  const comments = (fields.comment?.comments ?? []).map(c => c.body).map(adfToText)
  return {
    ticket_id: issue.key ?? '',
    source: 'jira',
    url: issue.key ? `${String(fields.self ?? '').split('/rest/')[0]}/browse/${issue.key}` : '',
    title: fields.summary ?? '',
    description: adfToText(fields.description),
    severity: fields.severity?.name ?? fields.priority?.name ?? '',
    priority: fields.priority?.name ?? '',
    status: fields.status?.name ?? '',
    created_at: parseDate(fields.created) ?? '',
    updated_at: parseDate(fields.updated) ?? '',
    closed_at: parseDate(fields.resolutiondate) ?? '',
    reporter: fields.reporter?.displayName ?? '',
    owner: fields.assignee?.displayName ?? '',
    module_raw: toArray(fields.components).join(';'),
    component_raw: toArray(fields.components).join(';'),
    tags: toArray(fields.labels),
    version_raw: toArray(fields.fixVersions).join(';'),
    phase_hint_raw: '',
    comments,
    raw_ref: `jira:${issue.key}`,
  }
}

/**
 * 拉取禅道 Bug。
 * @param {object} config 工作区配置
 * @param {object} options 选项
 * @param {number} [options.limit] 最多拉取条数
 * @param {string} [options.since] 增量起点（ISO）
 * @returns {Promise<{records: object[], raw: object, pages: number}>} 拉取结果
 */
export async function fetchZentao(config, options = {}) {
  const settings = config.zentao ?? {}
  const token = readToken('zentao')
  const base = String(settings.base_url).replace(/\/+$/, '')
  const limit = Math.min(options.limit ?? settings.limit ?? 200, settings.max ?? 1000)
  const pageSize = Math.min(settings.page_size ?? 50, 100)
  const records = []
  const raw = { bugs: [] }
  let pages = 0
  for (let page = 1; records.length < limit; page += 1) {
    const url = `${base}/api.php?m=bug&f=list&t=json&limit=${pageSize}&page=${page}`
    const response = await fetchWithTimeout(url, {
      headers: { Token: token, Accept: 'application/json' },
    })
    if (!response.ok) {
      throw new Error(`禅道拉取失败 HTTP ${response.status}: ${await response.text()}`)
    }
    const payload = await response.json()
    const bugs = payload?.bugs ?? []
    raw.bugs.push(...bugs)
    records.push(...bugs.map(toZentaoRecord))
    pages += 1
    if (!bugs.length || bugs.length < pageSize) break
  }
  return { records: records.slice(0, limit), raw, pages }
}

/**
 * 把一条禅道 bug 转成归一化记录。
 * @param {object} bug 禅道 bug
 * @returns {object} 归一化记录
 */
function toZentaoRecord(bug) {
  return {
    ticket_id: String(bug.id ?? ''),
    source: 'zentao',
    url: bug.url ?? '',
    title: bug.title ?? '',
    description: bug.steps ?? '',
    severity: bug.severity ?? '',
    priority: bug.pri ?? '',
    status: bug.status ?? '',
    created_at: parseDate(bug.openedDate) ?? '',
    updated_at: parseDate(bug.lastEditedDate) ?? '',
    closed_at: parseDate(bug.closedDate) ?? '',
    reporter: bug.openedBy?.realname ?? bug.openedBy?.name ?? '',
    owner: bug.assignedTo?.realname ?? bug.assignedTo?.name ?? '',
    module_raw: String(bug.module ?? ''),
    component_raw: '',
    tags: [],
    version_raw: String(bug.fixedBuild ?? bug.openedBuild ?? ''),
    phase_hint_raw: String(bug.branch ?? ''),
    comments: [],
    raw_ref: `zentao:${bug.id}`,
  }
}

/**
 * 拉取 GitLab Issues。
 * @param {object} config 工作区配置
 * @param {object} options 选项
 * @param {number} [options.limit] 最多拉取条数
 * @param {string} [options.since] 增量起点（ISO）
 * @returns {Promise<{records: object[], raw: object, pages: number}>} 拉取结果
 */
export async function fetchGitlab(config, options = {}) {
  const settings = config.gitlab ?? {}
  const token = readToken('gitlab')
  const base = String(settings.base_url).replace(/\/+$/, '')
  const project = settings.project_id ?? settings.project_key
  if (!project) throw new Error('未配置 gitlab.project_id')
  const limit = Math.min(options.limit ?? settings.limit ?? 200, settings.max ?? 1000)
  const pageSize = Math.min(settings.page_size ?? 50, 100)
  const records = []
  const raw = { issues: [] }
  let pages = 0
  for (let page = 1; records.length < limit; page += 1) {
    const url = `${base}/api/v4/projects/${encodeURIComponent(project)}/issues?per_page=${pageSize}&page=${page}&state=all`
    const response = await fetchWithTimeout(url, {
      headers: { 'PRIVATE-TOKEN': token, Accept: 'application/json' },
    })
    if (!response.ok) {
      throw new Error(`GitLab 拉取失败 HTTP ${response.status}: ${await response.text()}`)
    }
    const issues = await response.json()
    raw.issues.push(...issues)
    records.push(...issues.map(toGitlabRecord))
    pages += 1
    if (!issues.length || issues.length < pageSize) break
  }
  return { records: records.slice(0, limit), raw, pages }
}

/**
 * 把一条 GitLab issue 转成归一化记录。
 * @param {object} issue GitLab issue
 * @returns {object} 归一化记录
 */
function toGitlabRecord(issue) {
  return {
    ticket_id: String(issue.iid ?? ''),
    source: 'gitlab',
    url: issue.web_url ?? '',
    title: issue.title ?? '',
    description: issue.description ?? '',
    severity: issue.severity ?? '',
    priority: issue.priority ?? '',
    status: issue.state ?? '',
    created_at: parseDate(issue.created_at) ?? '',
    updated_at: parseDate(issue.updated_at) ?? '',
    closed_at: issue.closed_at ? (parseDate(issue.closed_at) ?? '') : '',
    reporter: issue.author?.name ?? '',
    owner: issue.assignee?.name ?? '',
    module_raw: toArray(issue.labels).join(';'),
    component_raw: '',
    tags: toArray(issue.labels),
    version_raw: issue.milestone?.title ?? '',
    phase_hint_raw: '',
    comments: [],
    raw_ref: `gitlab:${issue.iid}`,
  }
}

/**
 * 按 provider 拉取问题单。
 * @param {string} provider provider 名
 * @param {object} config 工作区配置
 * @param {object} options 选项
 * @returns {Promise<{records: object[], raw: object, pages: number}>} 拉取结果
 */
export async function fetchIssues(provider, config, options = {}) {
  if (provider === 'jira') return fetchJira(config, options)
  if (provider === 'zentao') return fetchZentao(config, options)
  if (provider === 'gitlab') return fetchGitlab(config, options)
  throw new Error(`不支持的 provider: ${provider}`)
}

/**
 * 把原始响应写进缓存目录，便于复现与重放。
 * @param {string} cacheDir cache 目录绝对路径
 * @param {string} provider provider 名
 * @param {object} raw 原始响应
 * @param {string} [day] 日期标签
 * @returns {Promise<string>} 缓存文件路径
 */
export async function writeCache(cacheDir, provider, raw, day = new Date().toISOString().slice(0, 10)) {
  const dir = path.join(cacheDir, provider)
  await mkdir(dir, { recursive: true })
  const file = path.join(dir, `${day}.json`)
  await writeFile(file, `${JSON.stringify(raw, null, 2)}\n`, 'utf8')
  return file
}
