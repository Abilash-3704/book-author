import { useState } from 'react'

const DEPTHS = [
  { value: 'Conceptual — intuition and analogies, minimal math', label: 'Conceptual' },
  { value: 'Conceptual + mathematical — derivations included, proofs optional', label: 'Conceptual + Mathematical' },
  { value: 'Implementation-focused — code examples, practical projects', label: 'Implementation-focused' },
  { value: 'Rigorous — theorem-proof style, graduate level', label: 'Rigorous' },
]

export default function BookForm({ onSubmit, loading }) {
  const [form, setForm] = useState({
    topic:         '',
    audience:      '',
    depth:         DEPTHS[0].value,
    chapter_count: 3,
  })

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))

  const handleSubmit = (e) => {
    e.preventDefault()
    if (!form.topic.trim() || !form.audience.trim()) return
    onSubmit({ ...form, chapter_count: Number(form.chapter_count) })
  }

  return (
    <div className="min-h-dvh flex flex-col items-center justify-center px-4 py-16">
      {/* Ambient glow */}
      <div
        aria-hidden
        className="pointer-events-none fixed inset-0"
        style={{
          background: 'radial-gradient(ellipse 70% 55% at 50% 0%, rgba(200,144,42,0.08) 0%, transparent 70%)',
        }}
      />

      <div className="w-full max-w-xl relative">
        {/* Header */}
        <div className="text-center mb-10">
          <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-card border border-border mb-5">
            <span className="text-2xl select-none" role="img" aria-label="quill">✍️</span>
          </div>
          <h1 className="text-3xl font-semibold text-ink-1 tracking-tight">Author a Textbook</h1>
          <p className="mt-2 text-ink-2 text-sm">Define your book. The agents handle the rest.</p>
        </div>

        {/* Card */}
        <form
          onSubmit={handleSubmit}
          className="bg-card border border-border rounded-2xl p-8 flex flex-col gap-6"
          style={{ boxShadow: '0 0 0 1px rgba(255,255,255,0.03), 0 24px 64px rgba(0,0,0,0.4)' }}
        >
          {/* Topic */}
          <label className="flex flex-col gap-1.5">
            <span className="text-xs font-medium text-ink-2 tracking-widest uppercase">Topic</span>
            <input
              className="field-input"
              type="text"
              placeholder="e.g. Introduction to Machine Learning"
              value={form.topic}
              onChange={set('topic')}
              required
              disabled={loading}
            />
          </label>

          {/* Audience */}
          <label className="flex flex-col gap-1.5">
            <span className="text-xs font-medium text-ink-2 tracking-widest uppercase">Audience</span>
            <input
              className="field-input"
              type="text"
              placeholder="e.g. Undergraduate CS students, no prior ML experience"
              value={form.audience}
              onChange={set('audience')}
              required
              disabled={loading}
            />
          </label>

          {/* Depth */}
          <label className="flex flex-col gap-1.5">
            <span className="text-xs font-medium text-ink-2 tracking-widest uppercase">Depth</span>
            <select
              className="field-input cursor-pointer"
              value={form.depth}
              onChange={set('depth')}
              disabled={loading}
              style={{ appearance: 'none', backgroundImage: `url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 12 12'%3E%3Cpath fill='%238a8595' d='M6 8L1 3h10z'/%3E%3C/svg%3E")`, backgroundRepeat: 'no-repeat', backgroundPosition: 'right 1rem center' }}
            >
              {DEPTHS.map((d) => (
                <option key={d.value} value={d.value} style={{ background: '#12121e' }}>
                  {d.label}
                </option>
              ))}
            </select>
          </label>

          {/* Chapter count */}
          <label className="flex flex-col gap-2">
            <div className="flex justify-between items-center">
              <span className="text-xs font-medium text-ink-2 tracking-widest uppercase">Chapters</span>
              <span className="text-amber font-semibold text-lg tabular-nums">{form.chapter_count}</span>
            </div>
            <input
              type="range"
              min={2}
              max={10}
              step={1}
              value={form.chapter_count}
              onChange={set('chapter_count')}
              disabled={loading}
              className="w-full h-1.5 rounded-full cursor-pointer"
              style={{
                appearance: 'none',
                background: `linear-gradient(to right, #c8902a ${((form.chapter_count - 2) / 8) * 100}%, #252540 0%)`,
              }}
            />
            <div className="flex justify-between text-xs text-ink-3">
              <span>2</span><span>10</span>
            </div>
          </label>

          {/* Submit */}
          <button
            type="submit"
            disabled={loading || !form.topic.trim() || !form.audience.trim()}
            className="mt-2 w-full py-3.5 rounded-xl font-medium text-sm transition-all duration-200"
            style={{
              background:  loading ? '#1e1e30' : 'linear-gradient(135deg, #c8902a, #e8a838)',
              color:       loading ? '#55535f' : '#09090f',
              cursor:      loading ? 'not-allowed' : 'pointer',
              boxShadow:   loading ? 'none' : '0 4px 24px rgba(200,144,42,0.3)',
            }}
          >
            {loading ? 'Starting…' : 'Begin Writing →'}
          </button>
        </form>

        <p className="text-center text-ink-3 text-xs mt-5">
          Powered by Groq · LangGraph · Llama 3.3 70B
        </p>
      </div>
    </div>
  )
}
