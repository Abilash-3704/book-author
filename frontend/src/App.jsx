import { useState } from 'react'
import BookForm       from './components/BookForm'
import GeneratingView from './components/GeneratingView'
import BookViewer     from './components/BookViewer'

function parseSseLine(line) {
  if (!line.startsWith('data: ')) return null
  try { return JSON.parse(line.slice(6)) } catch { return null }
}

export default function App() {
  const [phase,           setPhase]           = useState('form')
  const [spec,            setSpec]            = useState(null)
  const [plannedChapters, setPlannedChapters] = useState([])
  const [chapterStatus,   setChapterStatus]   = useState({})   // id → 'pending'|'approved'|'escalated'|'error'
  const [chapterNodes,    setChapterNodes]    = useState({})   // id → { writer:{count,revision}, fact_checker:{...}, ... }
  const [pipelineStep,    setPipelineStep]    = useState(null) // 'curriculum'|'chapters'|'assembling'
  const [markdown,        setMarkdown]        = useState('')
  const [error,           setError]           = useState(null)
  const [submitting,      setSubmitting]      = useState(false)

  const handleEvent = (event) => {
    if (event.type === 'curriculum') {
      setPlannedChapters(event.chapters)
      setChapterStatus(Object.fromEntries(event.chapters.map((c) => [c.id, 'pending'])))
      setChapterNodes(Object.fromEntries(event.chapters.map((c) => [c.id, {}])))
      setPipelineStep('chapters')
    }

    if (event.type === 'chapter_node') {
      setChapterNodes((prev) => {
        const chapNodes  = prev[event.chapter_id] || {}
        const existing   = chapNodes[event.node]  || { count: 0 }
        const updated    = { ...existing, count: existing.count + 1, status: 'done' }

        if (event.node === 'writer')       updated.revision = event.revision
        if (event.node === 'fact_checker') { updated.total = event.total; updated.flagged = event.flagged }
        if (event.node === 'consistency')  { updated.critical = event.critical; updated.warnings = event.warnings }
        if (event.node === 'style')        updated.score = event.score

        return { ...prev, [event.chapter_id]: { ...chapNodes, [event.node]: updated } }
      })
    }

    if (event.type === 'chapter_done') {
      setChapterStatus((prev) => ({ ...prev, [event.chapter_id]: event.status }))
    }

    if (event.type === 'assembling') setPipelineStep('assembling')

    if (event.type === 'complete') { setMarkdown(event.markdown); setPhase('done') }

    if (event.type === 'error') { setError(event.message); setPhase('form'); setSubmitting(false) }
  }

  const handleSubmit = async (formData) => {
    setSpec(formData)
    setPlannedChapters([])
    setChapterStatus({})
    setChapterNodes({})
    setPipelineStep('curriculum')
    setMarkdown('')
    setError(null)
    setSubmitting(true)
    setPhase('generating')

    try {
      const response = await fetch('/generate', {
        method:  'POST',
        headers: { 'Content-Type': 'application/json' },
        body:    JSON.stringify(formData),
      })
      if (!response.ok) throw new Error(`Server error ${response.status}`)

      const reader  = response.body.getReader()
      const decoder = new TextDecoder()
      let   buffer  = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const chunks = buffer.split('\n\n')
        buffer = chunks.pop()
        for (const chunk of chunks)
          for (const line of chunk.split('\n')) {
            const ev = parseSseLine(line.trim())
            if (ev) handleEvent(ev)
          }
      }
    } catch (err) {
      setError(err.message)
      setPhase('form')
    } finally {
      setSubmitting(false)
    }
  }

  const reset = () => {
    setPhase('form'); setSpec(null); setPlannedChapters([])
    setChapterStatus({}); setChapterNodes({}); setPipelineStep(null)
    setMarkdown(''); setError(null)
  }

  if (phase === 'generating')
    return <GeneratingView spec={spec} plannedChapters={plannedChapters}
             chapterStatus={chapterStatus} chapterNodes={chapterNodes}
             pipelineStep={pipelineStep} />

  if (phase === 'done')
    return <BookViewer markdown={markdown} spec={spec} onReset={reset} />

  return (
    <>
      {error && (
        <div className="fixed top-4 left-1/2 -translate-x-1/2 z-50 px-5 py-3 rounded-xl text-sm animate-fade-in"
          style={{ background: 'rgba(204,85,85,0.12)', border: '1px solid rgba(204,85,85,0.3)', color: '#cc5555' }}>
          {error}
        </div>
      )}
      <BookForm onSubmit={handleSubmit} loading={submitting} />
    </>
  )
}
