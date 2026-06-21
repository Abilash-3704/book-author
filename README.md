# Multi-Agent Autonomous Textbook Author

A multi-agent pipeline that autonomously generates structured, pedagogically sound textbooks from a single user specification — built on LangGraph, Groq (free tier), and a shared Knowledge Ledger.

## What it does

Given a topic, audience, and depth specification, the system:

1. Plans a full curriculum with chapters, learning objectives, and concept dependencies
2. Writes each chapter with awareness of everything already written
3. Fact-checks every claim against Wikipedia and a local RAG corpus
4. Ensures no term is redefined, no symbol reused inconsistently, and no example repeated
5. Assembles everything into a final Markdown document

## Architecture

```
User Specification
        │
        ▼
┌─────────────────────┐
│   Curriculum Agent  │  Plans chapters, builds concept dependency graph
└─────────┬───────────┘
          │  Fan out (parallel per chapter via LangGraph Send API)
          ▼
┌─────────────────────────────────────────────────┐
│              Per-Chapter Pipeline               │
│                                                 │
│  Writer → Fact-Checker → Consistency → Style   │
│     ▲          │               │                │
│     └─ revise ─┘               │                │
│     ▲                          │                │
│     └───────── revise ─────────┘                │
└─────────────────────────────────────────────────┘
          │  Fan in (LangGraph waits for all chapters)
          ▼
┌─────────────────────┐
│   Assembler Agent   │  Stitches chapters, glossary, bibliography → Markdown
└─────────────────────┘
```

### Agents

| Agent | Model | Role |
|---|---|---|
| Curriculum | `llama-3.3-70b-versatile` | Plans chapters, concept dependency DAG, style spec |
| Writer | `llama-3.3-70b-versatile` | Drafts prose; targeted rewrites on revision runs |
| Fact-Checker | `llama-3.1-8b-instant` | Three-tier RAG: local corpus → Wikipedia → flag |
| Consistency | `llama-3.1-8b-instant` | Diffs draft against Knowledge Ledger; atomic commit |
| Style | `llama-3.1-8b-instant` | Heuristic checks: reading level, passive voice, person consistency |
| Assembler | `llama-3.3-70b-versatile` | Merges chapters; generates ToC, glossary, bibliography |

### Knowledge Ledger

A shared SQLite database that acts as the system's long-term memory. Every term defined, symbol introduced, example used, and claim verified is stored here. Writer agents query the ledger before writing — they never redefine a term that a prior chapter already introduced.

**Optimistic locking** keeps parallel chapter agents consistent: each agent reads a versioned snapshot, and if the ledger changes before it commits, it re-fetches the delta and re-runs conflict detection before retrying.

## Tech stack

| Layer | Technology |
|---|---|
| LLM inference | [Groq free tier](https://console.groq.com) — Llama 3.3 70B + Llama 3.1 8B |
| Orchestration | [LangGraph](https://github.com/langchain-ai/langgraph) — stateful graph, `Send` API for parallel chapters, `MemorySaver` checkpointing |
| Backend API | FastAPI + SSE streaming — per-node progress events pushed to the browser in real time |
| Frontend | React 18 + Vite + Tailwind CSS — live pipeline tracker, per-chapter node badges, book viewer |
| Ledger storage | SQLite + SQLAlchemy (async) |
| Vector similarity | ChromaDB + `sentence-transformers` (all-MiniLM-L6-v2, local, no API key) |
| Fact retrieval | Local corpus → Wikipedia REST API → auto-flag |

## Setup

### 1. Get a free Groq API key

Sign up at [console.groq.com](https://console.groq.com) — no credit card required.

### 2. Install Python dependencies

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Configure

```bash
cp .env.example .env
# Edit .env — set GROQ_API_KEY=your_key_here (only required change)
```

### 4. Run — web UI (recommended)

Start the FastAPI backend and the React dev server in two terminals:

```bash
# Terminal 1 — backend (from repo root)
source .venv/bin/activate
uvicorn src.api:app --reload

# Terminal 2 — frontend (from repo root)
cd frontend
npm install
npm run dev
```

Open [http://localhost:5173](http://localhost:5173). Fill in a topic, audience, and depth — the UI streams live progress as each agent runs, then renders the finished book.

### 5. Run — command line (no UI)

```bash
python main.py
```

Generates a hardcoded 3-chapter Python textbook and writes it to `output/python_intro_v1.md`.

## Demo

<!-- Add a screenshot or GIF here once you have one.
     Suggested: record a short GIF of the generating view (chapter cards + node badges lighting up)
     and drop it here as: ![Demo](docs/demo.gif) -->

## Sample output

The system generates a complete Markdown document with table of contents, chapter prose, glossary (all terms from the Knowledge Ledger), and a deduplicated bibliography of verified citations.

```markdown
# Introduction to Python Programming

**Audience:** First-year CS students with no prior programming experience
**Depth:** Conceptual with worked examples

## Table of Contents

1. Introduction to Programming
2. Control Structures and Functions
3. Data Structures and File I/O

---

## Chapter 1: Introduction to Programming

As we begin our introduction to programming, it's essential to understand
the fundamental concepts that form the basis of all programming languages.
Variables are used to store and manipulate data in a program...

---

## Glossary

**variable** *(introduced in Chapter 1)*
A named location in memory that holds a value...

## Bibliography

1. [Wikipedia — Python (programming language)](https://en.wikipedia.org/...)
   *Claim:* Python was created by Guido van Rossum and first released in 1991.
```

## Tests

```bash
python -m pytest tests/unit/ -v
```

## Key design decisions

- **TypedDict state** (not Pydantic) — LangGraph checkpoints state as JSON; TypedDict serialises cleanly with no overhead
- **Append-only ledger** — rejected chapter entries are marked `superseded=True` rather than deleted, preserving the full audit trail
- **Style never blocks** — factual errors and term conflicts hard-fail; style issues attach as editorial notes so a fixable chapter doesn't stall the pipeline
- **Three-tier fact retrieval** — local corpus (fast, confident) → Wikipedia (broad coverage) → auto-flag (nothing found); web search is the escape hatch, not the default

See [CLAUDE.md](CLAUDE.md) for the full architecture specification.
