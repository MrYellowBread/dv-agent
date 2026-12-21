/**
 * Client half of the dv-issue-analysis bundle.
 *
 * Contributes two surfaces to the Web page:
 *
 * 1. A keyed Tool view for `issue_reports`, so the four-dimension distribution
 *    of a completed analysis renders as a card in the conversation instead of a
 *    raw JSON payload.
 * 2. A right-Sidebar tab type showing the latest generated report
 *    (`.dv-agent/issues/reports/latest.json`), reachable from the Sidebar's
 *    guide page.
 *
 * Everything is registered through slots and the Sidebar's public faces; the
 * module reads no other plugin's DOM and requires no Harness Client package at
 * runtime. Styling uses only `--dsw-alias-*` theme tokens so light and dark
 * themes both hold.
 */
window.__ModuleLoader__.load({
  id: '@local/dv-issue-analysis',
  factory(require) {
    const React = require('react')
    const h = React.createElement

    /** This bundle's locale namespace. */
    const NS = 'dvIssueAnalysis'
    /** Tab id: the implementation identity its body and title register under. */
    const REPORT_TAB_ID = '@local/dv-issue-analysis/report'
    /** Tab kind named by `openTab`. */
    const REPORT_TAB_KIND = 'issueAnalysisReport'
    /** Report path, relative to the Session workspace root. */
    const REPORT_PATH = '.dv-agent/issues/reports/latest.json'
    /** Tool name whose settled result renders the distribution card. */
    const REPORT_TOOL = 'issue_reports'
    /** Four dimensions in display order. */
    const DIMENSIONS = [
      ['module', 'dimensionModule'],
      ['error_type', 'dimensionErrorType'],
      ['root_cause', 'dimensionRootCause'],
      ['phase', 'dimensionPhase'],
    ]

    const zh = {
      panel: '问题单分析',
      openPanel: '打开问题单分析报表',
      reportTitle: '问题单分析',
      refresh: '刷新',
      loading: '读取报表…',
      empty: '还没有报表',
      emptyHint: '先让 agent 跑一次 issue_reports，报表会写到这里。',
      missing: '读不到报表文件',
      missingHint: '在项目根执行一次问题单分析后就会生成 {path}。',
      failed: '读取失败',
      generatedAt: '生成时间',
      counts: '问题单 {tickets} · 已标注 {labels} · 已确认 {confirmed} · 待复核 {pending}',
      rewriteRate: '人工改写率',
      notApplicable: 'n/a（无复核记录）',
      noTimeline: '未配置里程碑时间线，阶段结论置信度受限。',
      distribution: '四维分布',
      other: '其余',
      cardTitle: '问题单分析报表',
      cardSummary: '共 {tickets} 条问题单，已标注 {labels} 条',
      cardFiles: '报表已落盘',
      dimensionModule: '模块',
      dimensionErrorType: '错误类型',
      dimensionRootCause: '根因',
      dimensionPhase: '阶段',
      guideTitle: '问题单分析',
      guideDescription: '查看历史问题单的模块、类型、根因与阶段分布',
    }

    const en = {
      panel: 'Issue analysis',
      openPanel: 'Open the issue-analysis report',
      reportTitle: 'Issue analysis',
      refresh: 'Refresh',
      loading: 'Reading report…',
      empty: 'No report yet',
      emptyHint: 'Run issue_reports once and the report lands here.',
      missing: 'Cannot read the report file',
      missingHint: 'It appears after one analysis run at {path}.',
      failed: 'Read failed',
      generatedAt: 'Generated',
      counts: '{tickets} tickets · {labels} labeled · {confirmed} confirmed · {pending} to review',
      rewriteRate: 'Human rewrite rate',
      notApplicable: 'n/a (no review records)',
      noTimeline: 'No milestone timeline configured; phase conclusions stay low-confidence.',
      distribution: 'Four-dimension distribution',
      other: 'other',
      cardTitle: 'Issue-analysis report',
      cardSummary: '{tickets} tickets, {labels} labeled',
      cardFiles: 'Report files written',
      dimensionModule: 'Module',
      dimensionErrorType: 'Error type',
      dimensionRootCause: 'Root cause',
      dimensionPhase: 'Phase',
      guideTitle: 'Issue analysis',
      guideDescription: 'Module, error type, root cause, and phase of historical issue tickets',
    }

    /**
     * Fill `{name}` placeholders.
     * @param {string} template message template
     * @param {Record<string, unknown>} values replacement values
     * @returns {string} the filled message
     */
    function fill(template, values) {
      return String(template).replace(/\{(\w+)\}/g, (match, key) => (
        values[key] === undefined || values[key] === null ? match : String(values[key])
      ))
    }

    /**
     * Read the first JSON object out of a tool result's content blocks.
     * @param {readonly object[]} content tool result content blocks
     * @returns {object|null} the parsed value, or null when absent
     */
    function resultJson(content) {
      for (const block of content ?? []) {
        if (block?.type !== 'text' || typeof block.text !== 'string') continue
        const text = block.text.trim()
        if (!text.startsWith('{')) continue
        try {
          return JSON.parse(text)
        } catch { /* try the next block */ }
      }
      return null
    }

    /** Shared style tokens for a compact card surface. */
    const cardStyle = {
      border: '1px solid var(--dsw-alias-border-l2)',
      borderRadius: 8,
      background: 'var(--dsw-alias-card-fill)',
      padding: '10px 12px',
      display: 'flex',
      flexDirection: 'column',
      gap: 8,
      fontSize: 13,
      lineHeight: '20px',
      color: 'var(--dsw-alias-label-primary)',
    }

    /** One distribution row: label, bar, count. */
    function DistributionRow(props) {
      const { title, items, total, otherText } = props
      if (!items || !items.length) return null
      const max = Math.max(...items.map(item => item.count), 1)
      return h('div', { style: { display: 'flex', flexDirection: 'column', gap: 3 } }, [
        h('span', {
          key: 'title',
          style: { color: 'var(--dsw-alias-label-tertiary)', fontSize: 12 },
        }, title),
        ...items.slice(0, 5).map((item, index) => h('div', {
          key: `row-${index}`,
          style: { display: 'flex', alignItems: 'center', gap: 8 },
        }, [
          h('span', {
            key: 'label',
            title: item.label,
            style: {
              flex: '0 0 40%',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            },
          }, item.label),
          h('span', {
            key: 'bar',
            style: {
              flex: '1 1 auto',
              height: 6,
              borderRadius: 3,
              background: 'var(--dsw-alias-bg-layer-3)',
              position: 'relative',
              overflow: 'hidden',
            },
          }, h('span', {
            style: {
              position: 'absolute',
              inset: 0,
              width: `${Math.max(4, Math.round(item.count / max * 100))}%`,
              borderRadius: 3,
              background: 'var(--dsw-alias-brand-primary)',
            },
          })),
          h('span', {
            key: 'count',
            style: {
              flex: '0 0 auto',
              color: 'var(--dsw-alias-label-secondary)',
              fontVariantNumeric: 'tabular-nums',
            },
          }, String(item.count)),
        ])),
        total !== undefined
          ? h('span', {
            key: 'total',
            style: { color: 'var(--dsw-alias-label-tertiary)', fontSize: 12 },
          }, `${otherText ?? ''} ${total}`.trim())
          : null,
      ].filter(Boolean))
    }

    /**
     * The `issue_reports` tool row: a card summarizing one analysis run.
     * @param {object} props tool-call props with the settled result at `result` phase
     * @returns {object|null} the card, or null before the call settles
     */
    function ReportCard(props) {
      const { phase, block, t } = props
      if (phase !== 'result' || !block) return null
      const value = resultJson(block.content)
      if (!value) return null
      if (value.ok === false) {
        return h('div', { style: cardStyle }, h('span', {
          style: { color: 'var(--dsw-alias-state-warn-primary)' },
        }, value.reason ?? t('failed')))
      }
      const counts = value.counts ?? {}
      return h('div', { style: cardStyle }, [
        h('div', {
          key: 'head',
          style: { display: 'flex', justifyContent: 'space-between', gap: 12, alignItems: 'baseline' },
        }, [
          h('span', { key: 'title', style: { fontWeight: 600 } }, t('cardTitle')),
          h('span', {
            key: 'sum',
            style: { color: 'var(--dsw-alias-label-tertiary)', fontSize: 12 },
          }, fill(t('cardSummary'), { tickets: counts.tickets ?? 0, labels: counts.labels ?? 0 })),
        ]),
        h('div', {
          key: 'dims',
          style: {
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))',
            gap: 12,
          },
        }, DIMENSIONS.map(([dimension, titleKey]) => h(DistributionRow, {
          key: dimension,
          title: t(titleKey),
          items: value.distributions?.[dimension],
        }))),
        h('span', {
          key: 'files',
          style: { color: 'var(--dsw-alias-label-tertiary)', fontSize: 12 },
        }, `${t('cardFiles')}: ${value.out_dir ?? ''}`),
      ].filter(Boolean))
    }

    /**
     * Read the latest report JSON for one Session.
     * @param {object} remote Client Remote face
     * @param {string} sessionId Session identity
     * @param {AbortSignal} signal cancellation
     * @returns {Promise<{state: string, report?: object, message?: string}>} read outcome
     */
    async function readReport(remote, sessionId, signal) {
      try {
        const result = await remote.workspaceFiles.read(sessionId, REPORT_PATH, {}, signal)
        if (!result?.ok) {
          return { state: 'missing', message: result?.error?.message ?? '' }
        }
        return { state: 'ok', report: JSON.parse(result.value.text) }
      } catch (error) {
        return { state: 'error', message: error?.message ?? String(error) }
      }
    }

    /**
     * The right-Sidebar report page.
     * @param {object} props runtime props carrying the bound Session and copy
     * @returns {object} the page
     */
    function ReportPage(props) {
      const { sessionId, t, remote } = props
      const [outcome, setOutcome] = React.useState({ state: 'loading' })
      const [reloadKey, setReloadKey] = React.useState(0)

      React.useEffect(() => {
        const abort = new AbortController()
        let live = true
        setOutcome({ state: 'loading' })
        readReport(remote, sessionId, abort.signal).then((next) => {
          if (live) setOutcome(next)
        })
        return () => {
          live = false
          abort.abort()
        }
      }, [remote, sessionId, reloadKey])

      const header = h('div', {
        style: {
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 12,
          padding: '10px 14px',
          borderBottom: '1px solid var(--dsw-alias-border-l1)',
        },
      }, [
        h('span', { key: 'title', style: { fontWeight: 600 } }, t('reportTitle')),
        h('button', {
          key: 'refresh',
          type: 'button',
          onClick: () => setReloadKey(key => key + 1),
          style: {
            appearance: 'none',
            cursor: 'pointer',
            border: '1px solid var(--dsw-alias-border-l2)',
            background: 'var(--dsw-alias-button-tool-bar-fill)',
            color: 'var(--dsw-alias-label-secondary)',
            borderRadius: 6,
            padding: '2px 10px',
            fontSize: 12,
          },
        }, t('refresh')),
      ])

      let body
      if (outcome.state === 'loading') {
        body = h('span', { style: { color: 'var(--dsw-alias-label-tertiary)' } }, t('loading'))
      } else if (outcome.state === 'ok') {
        const report = outcome.report ?? {}
        const counts = {
          tickets: report.tickets ?? 0,
          labels: report.labels ?? 0,
          confirmed: report.confirmed ?? 0,
          pending: report.pending_review ?? 0,
        }
        body = h('div', { style: { display: 'flex', flexDirection: 'column', gap: 14 } }, [
          h('div', {
            key: 'meta',
            style: { display: 'flex', flexDirection: 'column', gap: 4, fontSize: 12, color: 'var(--dsw-alias-label-tertiary)' },
          }, [
            h('span', { key: 'time' }, `${t('generatedAt')}: ${report.generated_at ?? '-'}`),
            h('span', { key: 'counts' }, fill(t('counts'), counts)),
            h('span', { key: 'rate' }, `${t('rewriteRate')}: ${
              report.rewrite_rate === null || report.rewrite_rate === undefined
                ? t('notApplicable')
                : `${(report.rewrite_rate * 100).toFixed(1)}%`}`),
            report.timeline_phases ? null : h('span', {
              key: 'notl',
              style: { color: 'var(--dsw-alias-state-warn-primary)' },
            }, t('noTimeline')),
          ].filter(Boolean)),
          h('div', { key: 'dist', style: { display: 'flex', flexDirection: 'column', gap: 12 } },
            DIMENSIONS.map(([dimension, titleKey]) => h(DistributionRow, {
              key: dimension,
              title: t(titleKey),
              items: report.distributions?.[dimension],
            }))),
        ])
      } else if (outcome.state === 'missing') {
        body = h('div', {
          style: { display: 'flex', flexDirection: 'column', gap: 6, color: 'var(--dsw-alias-label-secondary)' },
        }, [
          h('span', { key: 'title', style: { fontWeight: 600 } }, t('empty')),
          h('span', { key: 'hint', style: { fontSize: 12 } }, t('emptyHint')),
          h('span', {
            key: 'path',
            style: { fontSize: 12, color: 'var(--dsw-alias-label-tertiary)', fontFamily: 'monospace' },
          }, REPORT_PATH),
        ])
      } else {
        body = h('div', {
          style: { display: 'flex', flexDirection: 'column', gap: 6, color: 'var(--dsw-alias-state-warn-primary)' },
        }, [
          h('span', { key: 'title', style: { fontWeight: 600 } }, t('missing')),
          h('span', { key: 'msg', style: { fontSize: 12 } }, outcome.message ?? ''),
          h('span', {
            key: 'hint',
            style: { fontSize: 12, color: 'var(--dsw-alias-label-tertiary)' },
          }, fill(t('missingHint'), { path: REPORT_PATH })),
        ])
      }

      return h('div', {
        style: {
          display: 'flex',
          flexDirection: 'column',
          height: '100%',
          minHeight: 0,
          color: 'var(--dsw-alias-label-primary)',
          fontSize: 13,
        },
      }, [header, h('div', {
        key: 'body',
        style: { padding: '12px 14px', overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 12 },
      }, body)])
    }

    /**
     * The tab chip title.
     * @param {object} props runtime props carrying copy
     * @returns {object} the title node
     */
    function ReportTitle(props) {
      return h('span', { style: { display: 'inline-flex', alignItems: 'center', gap: 6 } }, [
        h('span', {
          key: 'dot',
          'aria-hidden': true,
          style: {
            width: 8,
            height: 8,
            borderRadius: 2,
            background: 'var(--dsw-alias-state-business-primary)',
            display: 'inline-block',
          },
        }),
        h('span', { key: 'text' }, props.t('reportTitle')),
      ])
    }

    return {
      inject: ['slots', 'locale', 'remote', 'remote.workspaceFiles', 'sidebarRightTabs', 'sidebarRight'],
      apply(ctx) {
        ctx.effect(() => ctx.locale.register(NS, { zh, en }), 'dv-issue-analysis: dictionaries')
        // Bound once: the tab registry captures titles at open time and the guide
        // renders them on every draw, so both read the live language.
        const t = ctx.locale.bind(NS)

        // Report card in the chat flow, replacing the generic tool row.
        ctx.slots.inject('tool.call.toolview', () => ctx.slots.register(
          { name: 'tool.call.toolview', key: REPORT_TOOL, locale: NS },
          ReportCard,
        ))

        // Right-Sidebar tab type: definition, body, and chip title.
        ctx.effect(() => ctx.sidebarRightTabs.register({
          id: REPORT_TAB_ID,
          kind: REPORT_TAB_KIND,
          priority: 'extension',
          title: () => t('reportTitle'),
          guide: [{
            id: 'issue-analysis-report',
            order: 30,
            title: () => t('guideTitle'),
            description: () => t('guideDescription'),
          }],
        }), 'dv-issue-analysis: tab type')

        ctx.slots.inject('sidebar.right.pane.tab', () => ctx.slots.register({
          name: 'sidebar.right.pane.tab',
          key: REPORT_TAB_ID,
          locale: NS,
          // `sessionId` arrives from the seat's Session scope; only the Remote
          // face is injected here.
          inject: () => ({ remote: ctx.remote }),
        }, ReportPage))

        ctx.slots.inject('sidebar.right.pane.tab.title', () => ctx.slots.register({
          name: 'sidebar.right.pane.tab.title',
          key: REPORT_TAB_ID,
          locale: NS,
        }, ReportTitle))
      },
    }
  },
})
