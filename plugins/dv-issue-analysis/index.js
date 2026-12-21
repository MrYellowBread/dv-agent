/**
 * Host half of the dv-issue-analysis bundle.
 *
 * Registers nine model-facing tools that do the mechanical work of historical
 * issue-ticket analysis (ingest, evidence extraction, similarity, labeling,
 * phase dating, aggregation, calibration, timeline maintenance). The four
 * judgement dimensions themselves stay with the model, which reads the evidence
 * these tools return.
 *
 * Data lives in `<project>/.dv-agent/issues/`, following the workspace layout
 * owned by the `dv-shared` skill.
 */

import { isAbsolute, resolve } from 'node:path'
import { homedir } from 'node:os'
import { createTools } from './lib/tools.js'
import { workspaceOf } from './lib/store.js'

/**
 * Resolve the project root that owns `.dv-agent/issues/`.
 *
 * Order: the plugin row's `root` config, then the calling agent's session
 * working directory, then the Host process directory. A relative configured
 * root resolves against the session directory so a checked-in config keeps
 * working from any launch directory.
 * @param {object} config plugin row config
 * @returns {(exec: { agent?: object }) => Promise<string>} async resolver
 */
function rootResolver(config) {
  return async (exec) => {
    const sessionDir = exec?.agent?.session?.header?.cwd
      ?? await exec?.agent?.ctx?.workingDirectory?.ensure?.(exec.agent).catch(() => undefined)
      ?? process.cwd()
    const configured = typeof config?.root === 'string' ? config.root.trim() : ''
    if (!configured) return sessionDir
    if (configured === '~') return homedir()
    if (configured.startsWith('~/') || configured.startsWith('~\\')) {
      return resolve(homedir(), configured.slice(2))
    }
    return isAbsolute(configured) ? configured : resolve(sessionDir, configured)
  }
}

/**
 * Required Host services. Without this declaration Cordis refuses the service
 * read, so the plugin stays inactive in profiles that mount no tool registry.
 */
export const inject = ['tools']

/**
 * Register the issue-analysis tools on the calling context.
 * @param {object} ctx Cordis context carrying the tools service
 * @param {object} config validated plugin row config
 * @returns {void}
 */
export function apply(ctx, config = {}) {
  const resolveRoot = rootResolver(config)
  const tools = createTools({ resolveRoot, workspaceOf })
  ctx.effect(() => {
    const disposers = tools.map(definition => ctx.tools.register(definition))
    return () => {
      for (const dispose of disposers.reverse()) dispose()
    }
  }, 'dv-issue-analysis: tools')
}
