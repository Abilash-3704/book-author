/* GeneratingView — live pipeline progress with per-node chapter trackers */

// ─── Node definitions (order matters — matches pipeline sequence) ─────────
const NODES = [
  { key: 'writer',       label: 'Write'  },
  { key: 'fact_checker', label: 'Verify' },
  { key: 'consistency',  label: 'Check'  },
  { key: 'style',        label: 'Style'  },
]

const PIPELINE_STEPS = [
  { key: 'curriculum', label: 'Curriculum',  sub: 'Chapter plan & concept graph' },
  { key: 'chapters',   label: 'Writing',     sub: 'Parallel fact-check & revision loops' },
  { key: 'assembling', label: 'Assembling',  sub: 'ToC · Glossary · Bibliography' },
]

// ─── Status colours ────────────────────────────────────────────────────────
const STATUS_STYLE = {
  pending:   { dot: '#252540',  text: '#55535f' },
  active:    { dot: '#c8902a',  text: '#c8902a' },
  done:      { dot: '#4db374',  text: '#4db374' },
  flagged:   { dot: '#e89038',  text: '#e89038' },
  error:     { dot: '#cc5555',  text: '#cc5555' },
}

// ─── Node dot ─────────────────────────────────────────────────────────────
function NodeDot({ color, pulse }) {
  return (
    <span
      className={pulse ? 'animate-pulse-slow' : ''}
      style={{
        display: 'inline-block',
        width: 7, height: 7,
        borderRadius: '50%',
        background: color,
        flexShrink: 0,
      }}
    />
  )
}

// ─── Sub-label under each node badge ──────────────────────────────────────
function NodeMeta({ nodeKey, data }) {
  if (!data || data.status !== 'done') return null
  if (nodeKey === 'writer' && data.count > 1)
    return <span>rev&nbsp;×{data.count - 1}</span>
  if (nodeKey === 'fact_checker' && data.flagged > 0)
    return <span style={{ color: '#e89038' }}>{data.flagged}&nbsp;flagged</span>
  if (nodeKey === 'consistency' && data.critical > 0)
    return <span style={{ color: '#e89038' }}>{data.critical}&nbsp;conflict{data.critical > 1 ? 's' : ''}</span>
  if (nodeKey === 'style' && data.score !== undefined)
    return <span>{(data.score * 100).toFixed(0)}%</span>
  return null
}

// ─── Single node badge ─────────────────────────────────────────────────────
function NodeBadge({ nodeKey, label, data, isActive }) {
  const hasFlaggedIssue =
    (nodeKey === 'fact_checker' && data?.flagged > 0) ||
    (nodeKey === 'consistency'  && data?.critical > 0)

  let styleName = 'pending'
  if (data?.status === 'done') styleName = hasFlaggedIssue ? 'flagged' : 'done'
  else if (isActive)           styleName = 'active'

  const { dot, text } = STATUS_STYLE[styleName]

  return (
    <div className="flex flex-col items-center gap-1 min-w-0" style={{ flex: 1 }}>
      <div className="flex items-center gap-1.5">
        <NodeDot color={dot} pulse={isActive && styleName === 'active'} />
        <span className="text-xs font-medium truncate" style={{ color: text }}>{label}</span>
      </div>
      <span className="text-[10px] h-3 leading-tight" style={{ color: '#55535f' }}>
        <NodeMeta nodeKey={nodeKey} data={data} />
      </span>
    </div>
  )
}

// ─── Chapter card ──────────────────────────────────────────────────────────
function ChapterCard({ chapter, status, nodes }) {
  const isDone = status !== 'pending'

  // Which node is currently "active" (the one after the last completed node)
  const lastDoneIdx = NODES.reduce((acc, n, i) => nodes[n.key]?.status === 'done' ? i : acc, -1)
  const activeIdx   = isDone ? -1 : lastDoneIdx + 1

  const cardStyle = {
    pending:   { border: '#252540', glow: 'none' },
    approved:  { border: '#4db374', glow: '0 0 0 1px rgba(77,179,116,0.15)' },
    escalated: { border: '#e89038', glow: '0 0 0 1px rgba(232,144,56,0.15)' },
    error:     { border: '#cc5555', glow: '0 0 0 1px rgba(204,85,85,0.15)' },
  }
  const cs = cardStyle[status] || cardStyle.pending

  return (
    <div
      className="rounded-xl px-4 pt-3.5 pb-3 animate-slide-up"
      style={{
        background:  '#12121e',
        border:      `1px solid ${cs.border}`,
        boxShadow:   cs.glow,
        transition:  'border-color 0.4s, box-shadow 0.4s',
      }}
    >
      {/* Chapter title + overall status */}
      <div className="flex items-center justify-between gap-2 mb-3">
        <p className="text-sm font-medium text-ink-1 truncate">{chapter.title}</p>
        {!isDone && (
          <span className="flex items-center gap-1.5 text-xs text-ink-3 flex-shrink-0">
            <span className="w-1.5 h-1.5 rounded-full bg-amber inline-block animate-pulse-slow" />
            writing
          </span>
        )}
        {status === 'approved'  && <span className="text-xs font-medium flex-shrink-0" style={{ color: '#4db374' }}>Approved</span>}
        {status === 'escalated' && <span className="text-xs font-medium flex-shrink-0" style={{ color: '#e89038' }}>Escalated</span>}
        {status === 'error'     && <span className="text-xs font-medium flex-shrink-0" style={{ color: '#cc5555' }}>Error</span>}
      </div>

      {/* Node tracker row */}
      <div
        className="flex items-start gap-0 rounded-lg px-2 py-2"
        style={{ background: 'rgba(255,255,255,0.02)', border: '1px solid rgba(255,255,255,0.04)' }}
      >
        {NODES.map((n, i) => (
          <div key={n.key} className="flex items-center" style={{ flex: 1 }}>
            <NodeBadge
              nodeKey={n.key}
              label={n.label}
              data={nodes[n.key]}
              isActive={i === activeIdx}
            />
            {i < NODES.length - 1 && (
              <div style={{ width: 1, height: 16, background: '#252540', flexShrink: 0 }} />
            )}
          </div>
        ))}
      </div>
    </div>
  )
}

// ─── Left sidebar pipeline steps ──────────────────────────────────────────
function PipelineStep({ step, status }) {
  return (
    <div className="flex gap-3">
      <div className="flex flex-col items-center">
        {status === 'done' ? (
          <div className="w-7 h-7 rounded-full flex items-center justify-center flex-shrink-0"
            style={{ background: 'rgba(77,179,116,0.12)', border: '1.5px solid #4db374' }}>
            <svg width="11" height="11" viewBox="0 0 11 11" fill="none">
              <path d="M2 5.5l2.5 2.5 4.5-4.5" stroke="#4db374" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round"/>
            </svg>
          </div>
        ) : status === 'active' ? (
          <div className="w-7 h-7 rounded-full flex items-center justify-center flex-shrink-0"
            style={{ background: 'rgba(200,144,42,0.12)', border: '1.5px solid #c8902a' }}>
            <span className="w-2 h-2 rounded-full bg-amber animate-pulse-slow inline-block" />
          </div>
        ) : (
          <div className="w-7 h-7 rounded-full flex-shrink-0"
            style={{ background: 'transparent', border: '1.5px solid #252540' }} />
        )}
      </div>
      <div className="pb-5 min-w-0">
        <p className={`text-sm font-medium leading-none mb-0.5 ${status === 'waiting' ? 'text-ink-3' : 'text-ink-1'}`}>
          {step.label}
        </p>
        <p className="text-xs text-ink-3 leading-relaxed">{step.sub}</p>
      </div>
    </div>
  )
}

// ─── Main view ─────────────────────────────────────────────────────────────
export default function GeneratingView({ spec, plannedChapters, chapterStatus, chapterNodes, pipelineStep }) {
  const done     = Object.values(chapterStatus).filter((s) => s !== 'pending').length
  const total    = plannedChapters.length
  const progress = total > 0 ? (done / total) * 100 : 0

  const stepStatus = (key) => {
    if (key === 'curriculum') return pipelineStep !== null ? 'done' : 'active'
    if (key === 'chapters')   return pipelineStep === 'chapters'  ? 'active' : pipelineStep === 'assembling' ? 'done' : 'waiting'
    if (key === 'assembling') return pipelineStep === 'assembling' ? 'active' : 'waiting'
    return 'waiting'
  }

  return (
    <div className="min-h-dvh flex flex-col">
      <div aria-hidden className="pointer-events-none fixed inset-0"
        style={{ background: 'radial-gradient(ellipse 60% 40% at 50% 0%, rgba(200,144,42,0.06) 0%, transparent 65%)' }} />

      {/* Header */}
      <header className="border-b border-border px-6 py-4 flex items-center gap-3">
        <span className="text-base select-none">✍️</span>
        <div className="min-w-0">
          <h2 className="text-sm font-medium text-ink-1 truncate leading-none">{spec?.topic}</h2>
          <p className="text-xs text-ink-3 mt-0.5 truncate">{spec?.audience}</p>
        </div>
      </header>

      <div className="flex-1 flex flex-col md:flex-row overflow-hidden">
        {/* ── Left: pipeline ── */}
        <aside className="w-full md:w-64 border-b md:border-b-0 md:border-r border-border p-6 flex-shrink-0">
          <p className="text-xs font-medium text-ink-3 tracking-widest uppercase mb-5">Pipeline</p>
          {PIPELINE_STEPS.map((step) => (
            <PipelineStep key={step.key} step={step} status={stepStatus(step.key)} />
          ))}
        </aside>

        {/* ── Right: chapters ── */}
        <main className="flex-1 p-6 overflow-y-auto">
          <div className="max-w-2xl">
            {/* Progress bar */}
            {total > 0 && (
              <div className="mb-5">
                <div className="flex justify-between mb-1.5">
                  <span className="text-xs text-ink-3">Chapters</span>
                  <span className="text-xs text-ink-3 tabular-nums">{done}/{total}</span>
                </div>
                <div className="h-px rounded-full overflow-hidden" style={{ background: '#252540' }}>
                  <div className="h-full rounded-full transition-all duration-700"
                    style={{ width: `${progress}%`, background: 'linear-gradient(90deg, #c8902a, #e8a838)' }} />
                </div>
              </div>
            )}

            {/* Chapter cards */}
            {plannedChapters.length === 0 ? (
              <div className="flex items-center gap-2.5 text-ink-3 text-sm">
                <span className="w-1.5 h-1.5 rounded-full bg-amber inline-block animate-pulse-slow" />
                Waiting for curriculum agent…
              </div>
            ) : (
              <div className="flex flex-col gap-3">
                {plannedChapters.map((ch) => (
                  <ChapterCard
                    key={ch.id}
                    chapter={ch}
                    status={chapterStatus[ch.id] || 'pending'}
                    nodes={chapterNodes[ch.id] || {}}
                  />
                ))}
              </div>
            )}

            {pipelineStep === 'assembling' && (
              <div className="mt-4 flex items-center gap-2.5 text-sm text-ink-2 animate-fade-in">
                <span className="w-1.5 h-1.5 rounded-full bg-amber inline-block animate-pulse-slow" />
                Building glossary, bibliography, and table of contents…
              </div>
            )}
          </div>
        </main>
      </div>
    </div>
  )
}
