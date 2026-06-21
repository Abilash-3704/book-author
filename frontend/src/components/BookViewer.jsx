import ReactMarkdown from 'react-markdown'
import remarkGfm    from 'remark-gfm'

/* Custom renderers — make the rendered book look typographically beautiful */
const components = {
  h1: ({ children }) => (
    <h1 className="font-serif text-3xl font-semibold text-ink-1 mb-1 mt-0">{children}</h1>
  ),
  h2: ({ children }) => {
    const text = String(children)
    // Generate an id that matches the _anchor() slug in assembler.py so ToC links work
    const id = text.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')

    if (text === 'Table of Contents' || text === 'Glossary' || text === 'Bibliography') {
      return (
        <h2 id={id} className="font-sans text-xs font-medium tracking-widest uppercase text-ink-3 mt-10 mb-4"
          style={{ borderBottom: 'none', padding: 0 }}>
          {children}
        </h2>
      )
    }
    return (
      <h2 id={id} className="font-serif text-xl font-semibold text-ink-1 mt-10 mb-3 pb-3"
        style={{ borderBottom: '1px solid #252540' }}>
        {children}
      </h2>
    )
  },
  h3: ({ children }) => (
    <h3 className="font-sans text-xs font-semibold tracking-widest uppercase text-ink-3 mt-7 mb-2">
      {children}
    </h3>
  ),
  p:  ({ children }) => <p className="mb-5 leading-relaxed">{children}</p>,
  hr: () => <hr style={{ border: 'none', borderTop: '1px solid #252540', margin: '2.5rem 0' }} />,
  blockquote: ({ children }) => (
    <blockquote className="border-l-2 border-amber pl-4 py-1 my-5 text-ink-2 italic"
      style={{ borderLeftColor: '#c8902a', background: 'rgba(200,144,42,0.05)', borderRadius: '0 6px 6px 0', paddingRight: '1rem' }}>
      {children}
    </blockquote>
  ),
  strong: ({ children }) => <strong className="font-semibold" style={{ color: '#e8a838' }}>{children}</strong>,
  ol: ({ children }) => <ol className="list-decimal pl-5 mb-5 space-y-1">{children}</ol>,
  ul: ({ children }) => <ul className="list-disc pl-5 mb-5 space-y-1">{children}</ul>,
  code: ({ inline, children }) => inline
    ? <code className="px-1.5 py-0.5 rounded text-sm" style={{ background: 'rgba(255,255,255,0.06)', color: '#9ecfd0', fontFamily: 'monospace' }}>{children}</code>
    : <pre className="rounded-lg p-4 overflow-x-auto text-sm mb-4" style={{ background: '#0d0d1a', color: '#9ecfd0' }}><code>{children}</code></pre>,
}

function DownloadButton({ markdown, topic }) {
  const handleDownload = () => {
    const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' })
    const url  = URL.createObjectURL(blob)
    const a    = document.createElement('a')
    a.href     = url
    a.download = `${topic.toLowerCase().replace(/\s+/g, '_')}.md`
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <button
      onClick={handleDownload}
      className="flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-all duration-150"
      style={{ background: 'rgba(200,144,42,0.12)', color: '#c8902a', border: '1px solid rgba(200,144,42,0.3)' }}
      onMouseEnter={(e) => { e.currentTarget.style.background = 'rgba(200,144,42,0.2)' }}
      onMouseLeave={(e) => { e.currentTarget.style.background = 'rgba(200,144,42,0.12)' }}
    >
      <svg width="14" height="14" viewBox="0 0 14 14" fill="none">
        <path d="M7 1v8M4 6l3 3 3-3M2 12h10" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round"/>
      </svg>
      Download .md
    </button>
  )
}

export default function BookViewer({ markdown, spec, onReset }) {
  const topic = spec?.topic || 'Textbook'

  return (
    <div className="min-h-dvh flex flex-col animate-fade-in">
      {/* Sticky header */}
      <header
        className="sticky top-0 z-10 border-b border-border px-6 py-3 flex items-center justify-between"
        style={{ background: 'rgba(9,9,15,0.85)', backdropFilter: 'blur(12px)' }}
      >
        <div className="flex items-center gap-3 min-w-0">
          <span className="text-base select-none flex-shrink-0">📖</span>
          <span className="text-sm font-medium text-ink-1 truncate">{topic}</span>
        </div>
        <div className="flex items-center gap-3 flex-shrink-0">
          <DownloadButton markdown={markdown} topic={topic} />
          <button
            onClick={onReset}
            className="px-4 py-2 rounded-lg text-sm font-medium text-ink-2 transition-colors"
            style={{ border: '1px solid #252540' }}
            onMouseEnter={(e) => { e.currentTarget.style.color = '#e8e2d6'; e.currentTarget.style.borderColor = '#3a3a55' }}
            onMouseLeave={(e) => { e.currentTarget.style.color = '#8a8595'; e.currentTarget.style.borderColor = '#252540' }}
          >
            New Book
          </button>
        </div>
      </header>

      {/* Article */}
      <article className="flex-1 px-6 py-12">
        <div className="book-prose">
          <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
            {markdown}
          </ReactMarkdown>
        </div>
      </article>

      <footer className="border-t border-border px-6 py-4 text-center text-xs text-ink-3">
        Generated by Multi-Agent Autonomous Textbook Author · Groq · LangGraph
      </footer>
    </div>
  )
}
