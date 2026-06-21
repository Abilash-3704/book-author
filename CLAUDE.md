# Multi-Agent Autonomous Textbook Author
## Project & System Architecture

> A multi-agent pipeline that autonomously generates structured, factually verified, pedagogically sound textbooks from a single user specification — built on LangGraph, Groq (free tier), and a shared Knowledge Ledger.

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [System Architecture](#2-system-architecture)
3. [Agent Roles & Responsibilities](#3-agent-roles--responsibilities)
4. [Knowledge Ledger Design](#4-knowledge-ledger-design)
5. [LangGraph State Machine](#5-langgraph-state-machine)
6. [Revision Loop Behaviour](#6-revision-loop-behaviour)
7. [Data Flow & Message Passing](#7-data-flow--message-passing)
8. [Project Folder Structure](#8-project-folder-structure)
9. [Tech Stack](#9-tech-stack)
10. [Database Schema](#10-database-schema)
11. [Build Phases](#11-build-phases)
12. [Configuration Reference](#12-configuration-reference)
13. [Key Design Decisions](#13-key-design-decisions)
14. [Failure Modes & Mitigations](#14-failure-modes--mitigations)

---

## 1. Project Overview

### What it does

Given a topic, audience level, and depth specification, the system autonomously:

- Plans a full curriculum with chapters, learning objectives, and concept dependencies
- Writes each chapter section with awareness of everything already written
- Fact-checks every claim against a trusted corpus using RAG
- Ensures no term is redefined, no symbol is reused inconsistently, and no example repeats
- Enforces a consistent voice and reading level throughout
- Assembles everything into a final document (PDF / EPUB / Markdown)

### What makes it hard

A standard RAG pipeline retrieves and answers. This system writes a document that can be 300+ pages, produced by multiple independent agents running in parallel, where every part must feel like one author wrote it. The core challenge is **cross-agent consistency over a long-running, stateful generation process**.

### Input

```
Topic:    "Introduction to Machine Learning"
Audience: "Undergraduate CS students, no prior ML experience"
Depth:    "Conceptual + mathematical, not implementation-heavy"
Format:   "PDF textbook, 10 chapters, exercises per chapter"
```

### Output

A fully structured textbook with:
- Table of contents
- Per-chapter prose, examples, and diagrams
- End-of-chapter exercises (recall, application, synthesis)
- Bibliography with citations for every verified claim
- Glossary auto-generated from the Knowledge Ledger

---

## 2. System Architecture

### High-level overview

```
User Specification
        │
        ▼
┌─────────────────────┐
│   Curriculum Agent  │  ← Plans chapters, builds concept dependency graph
└─────────┬───────────┘
          │  Fan out (parallel per chapter)
          ▼
┌─────────────────────────────────────────────────────────┐
│                  Per-Chapter Pipeline                    │
│                                                         │
│  Writer ──► Fact-Checker ──► Consistency ──► Style      │
│     ▲            │                │                     │
│     └── revise ──┘                │                     │
│     ▲                             │                     │
│     └──────────── revise ─────────┘                     │
└─────────────────────────────────────────────────────────┘
          │
          ▼
┌─────────────────────┐
│   Assembler Agent   │  ← Stitches chapters, builds ToC, index, bibliography
└─────────────────────┘
          │
          ▼
     Final Output
   (PDF / EPUB / MD)
```

### Layered view

| Layer | Components | Purpose |
|---|---|---|
| Planning | Curriculum agent | Chapter order, objectives, concept graph |
| Content | Writer agent (×N chapters) | Draft prose, section by section |
| Verification | Fact-checker agent | RAG-verified claims, citations |
| Quality | Consistency agent, Style agent | Cross-chapter coherence, voice |
| Memory | Knowledge Ledger (SQLite + vector store) | Shared state across all agents |
| Output | Assembler agent | Final document compilation |

---

## 3. Agent Roles & Responsibilities

### 3.1 Curriculum Agent

**Model:** `llama-3.3-70b-versatile` via Groq (strongest free model for complex planning)

**Inputs:** User specification (topic, audience, depth, format)

**Outputs:**
- Ordered list of chapters with titles and learning objectives
- Concept dependency graph (DAG): which concepts must be understood before others
- Style specification: target reading level, tone, voice guidelines
- Initial Knowledge Ledger seed: prerequisite concepts assumed to be known

**How it works:**

The curriculum agent first queries a RAG corpus to understand the standard structure for the subject area. It then generates a concept dependency graph where each node is a teachable concept and each edge represents a prerequisite relationship. From this graph it derives chapter order using topological sort — concepts with no prerequisites come first.

```
Example concept graph (ML textbook):
  Linear Algebra ──► Matrix Operations ──► Linear Regression
  Calculus ──────► Gradient ──────────► Gradient Descent ──► Neural Networks
  Probability ───► Bayes Theorem ──────► Naive Bayes
```

**Key constraint:** The curriculum agent runs exactly once. Its output is immutable — all downstream agents treat it as ground truth.

---

### 3.2 Writer Agent

**Model:** `llama-3.3-70b-versatile` via Groq (best prose quality on the free tier)

**Inputs:**
- Chapter spec (title, objectives, concepts to cover)
- Full Knowledge Ledger snapshot (terms defined, symbols used, examples taken)
- Style specification from curriculum agent
- Fact-check annotations (on revision runs)
- Consistency flags (on revision runs)

**Outputs:** Draft prose for the chapter, structured as sections

**How it works:**

Before writing, the writer agent queries the Knowledge Ledger: "What terms, symbols, and examples have already been used?" It is instructed never to redefine a term that is already in the ledger, and to introduce all concepts from the dependency graph before using them.

If a concept needs to be referenced that hasn't been introduced yet, the writer flags it with `[PREREQ: concept_name]` — the consistency agent catches these and either resolves them or escalates.

On revision runs, the agent receives its previous draft plus a structured list of issues: which claims were flagged by the fact-checker, which terms conflicted with the ledger, which style rules were violated. It rewrites only the flagged sections, not the entire chapter.

**Revision awareness prompt structure:**
```
ORIGINAL DRAFT: [previous draft]

ISSUES TO FIX:
- Claim on line 42: "SVM was invented in 1990" — unverified. Correct year is 1992 (Boser et al.)
- Term "kernel" used on line 67 without definition — already defined in Chapter 3 as [definition]
- Style: 3 passive voice sentences flagged, lines 12, 28, 55

Rewrite only the flagged sections. Keep all verified content intact.
```

---

### 3.3 Fact-Checker Agent

**Model:** `llama-3.1-8b-instant` via Groq (fastest free model — this runs on every claim)

**Inputs:** Chapter draft

**Outputs:** List of annotations, one per factual claim:
```python
{
  "claim": "Gradient descent was introduced by Cauchy in 1847",
  "verified": True,
  "citation": "https://doi.org/...",
  "source": "Wikipedia / PubMed / local corpus",
  "confidence": 0.94,
  "flagged": False
}
```

**How it works:**

The fact-checker uses a three-tier retrieval strategy:

1. **Local corpus** (fastest): A pre-indexed vector store of trusted textbooks and papers you've licensed. If confidence > 0.85 from local retrieval, stop here.
2. **Wikipedia API**: For well-known facts — dates, names, definitions. Used when local corpus returns < 0.85 confidence.
3. **Live web search** (slowest): Only for obscure claims not in local corpus or Wikipedia.

Claims that cannot be verified at confidence > 0.70 are flagged with `"flagged": True` and returned to the writer for revision. Claims verified above threshold are stored in the ledger with their citation URL.

**What counts as a claim:** Specific named facts (dates, names, invented-by statements, statistics, mathematical theorems). General explanatory prose is not claim-checked.

---

### 3.4 Consistency Agent

**Model:** `llama-3.1-8b-instant` via Groq (structural checking, not generation — speed matters)

**Inputs:**
- Chapter draft (post fact-check)
- Full Knowledge Ledger snapshot

**Outputs:** List of consistency flags:
```python
{
  "conflict_type": "term_redefinition",  # or: symbol_reuse, example_repeat, prereq_missing
  "description": "'Kernel' defined here as X, but defined as Y in Chapter 3",
  "location": "section 2.3, paragraph 4",
  "severity": "critical"  # or: warning
}
```

**Conflict types:**

| Type | Description | Severity |
|---|---|---|
| `term_redefinition` | Term defined differently from its ledger entry | Critical |
| `symbol_reuse` | Symbol used with different meaning than ledger | Critical |
| `prereq_missing` | Concept used before it was introduced | Critical |
| `example_repeat` | Example used in a previous chapter | Warning |
| `notation_drift` | Notation inconsistent with established convention | Warning |

Only `critical` flags trigger a revision loop. `warning` flags are attached to the chapter as editorial notes for human review.

**Ledger commit:** After a chapter passes consistency check, the consistency agent commits all new definitions to the ledger as an atomic transaction. This write is gated — it only happens if the chapter has zero critical flags.

---

### 3.5 Style Agent

**Model:** `llama-3.1-8b-instant` via Groq

**Inputs:** Chapter draft, style specification

**Outputs:** Style score (0–1.0) and list of style issues

**What it checks:**
- Flesch-Kincaid reading grade level (target: set by user spec)
- Passive voice density (flag if > 15% of sentences)
- Second-person consistency ("you" vs "one" vs "the student")
- Sentence length variance (flag if too uniform — reads as robotic)
- Transition quality between sections

The style agent does not trigger a revision loop by default. It annotates the chapter with suggestions. Only if the style score falls below a configured threshold (default: 0.65) does it send the chapter back to the writer.

---

### 3.6 Assembler Agent

**Model:** `llama-3.3-70b-versatile` via Groq

**Inputs:** All approved chapters, Knowledge Ledger (final state)

**Outputs:**
- Table of contents (auto-generated from chapter/section structure)
- Cross-references resolved (internal links between chapters)
- Glossary (all terms from ledger, with chapter-of-introduction)
- Bibliography (all citation URLs from ledger's claims table)
- Final document exported to PDF / EPUB / Markdown via Pandoc

**How it works:**

The assembler reads all approved chapters in order and resolves forward/backward references — e.g., "see Chapter 7 for a deeper treatment of X" links that were inserted by writer agents. It then generates the front matter (ToC, preface) and back matter (glossary, index, bibliography) from the ledger, and passes everything to Pandoc for final rendering.

---

## 4. Knowledge Ledger Design

The Knowledge Ledger is the system's shared long-term memory. It is the mechanism that makes a multi-agent system produce coherent output.

### Why it exists

Without the ledger, a writer agent working on Chapter 8 has no way to know that Chapter 3 already defined "kernel", or that Chapter 5 used a ball-throwing example to explain kinematics. The ledger is the single source of truth for what has been said.

### Storage design

The ledger uses two complementary stores:

| Store | Technology | What it stores | Query pattern |
|---|---|---|---|
| Relational | SQLite (dev) / PostgreSQL (prod) | Structured records: terms, symbols, claims, examples | Exact lookups by chapter, type, symbol name |
| Vector | ChromaDB (dev) / Pinecone (prod) | Embeddings of term names and definitions | Semantic similarity search ("has anything like X been defined?") |

The vector store is critical for catching near-duplicates — cases where two agents define the same concept using different words. A cosine similarity threshold of 0.92 catches synonyms and paraphrases without false-positiving on genuinely different terms.

### Concurrency model

When chapters run in parallel, multiple writer agents may try to read and write the ledger simultaneously. The approach is **optimistic locking**:

1. Each agent reads the ledger at a version timestamp `T`
2. The agent processes its chapter using the `T` snapshot
3. Before committing, the agent checks: has the ledger been updated since `T`?
4. If yes: re-read the ledger delta, re-run consistency check on the delta, then commit
5. If no: commit directly

This avoids pessimistic locking (which would serialize all chapters) while still preventing dirty reads.

### Append-only writes

The ledger is append-only with soft deletes. If a chapter is rejected and revised, its ledger entries are marked `superseded = True` rather than deleted. This preserves the full audit trail and allows debugging of why a conflict was flagged.

---

## 5. LangGraph State Machine

### The ChapterState object

Every piece of information the pipeline needs flows through a single `TypedDict`:

```python
class ChapterState(TypedDict):
    # Identity
    chapter_id: str
    book_id: str

    # Input
    spec: dict                        # title, objectives, concepts, audience

    # Working content
    draft: str                        # current prose

    # Verification outputs
    fact_annotations: list[dict]      # one per claim: {claim, verified, citation, flagged}
    consistency_flags: list[dict]     # {conflict_type, description, severity}
    style_score: float
    style_issues: list[dict]

    # Loop guards (prevent infinite revision)
    fact_revision_count: int
    consistency_revision_count: int
    style_revision_count: int

    # Shared state snapshots
    ledger_snapshot: dict             # read at node entry, not mutated by agents
    concept_graph: dict               # read-only reference to curriculum output

    # Terminal state
    approved: bool
    escalated: bool                   # True if sent to human review
    escalation_reason: str
```

### Why TypedDict (not a class)?

LangGraph requires the state to be serialisable for checkpointing. `TypedDict` serialises cleanly to JSON. A dataclass or Pydantic model works too, but TypedDict has the least friction with LangGraph's internal state management.

### The graph definition

```
Entry: write
  │
  ▼
fact_check
  │
  ├─ claims pass ──────────────────────► consistency_check
  │                                              │
  └─ claims fail (count < 3) ──► write          ├─ no conflicts ──► style_check ──► END (approved)
  └─ claims fail (count ≥ 3) ──► human_review   │
                                                 ├─ conflicts (count < 2) ──► write
                                                 └─ conflicts (count ≥ 2) ──► human_review
```

### Conditional edge logic

```python
def route_after_factcheck(state: ChapterState) -> str:
    flagged = [a for a in state["fact_annotations"] if a["flagged"]]

    if not flagged:
        return "consistency_check"

    if state["fact_revision_count"] < 3:
        return "writer_revise_facts"

    # Exhausted retries — escalate to human
    return "human_review"


def route_after_consistency(state: ChapterState) -> str:
    critical = [
        f for f in state["consistency_flags"]
        if f["severity"] == "critical"
    ]

    if not critical:
        return "style_check"

    if state["consistency_revision_count"] < 2:
        return "writer_revise_consistency"

    return "human_review"


def route_after_style(state: ChapterState) -> str:
    if state["style_score"] >= 0.65:
        return END

    if state["style_revision_count"] < 2:
        return "writer_revise_style"

    # Style issues don't block approval — just flag them
    return END
```

### Checkpointing

Every node's input and output state is persisted to the checkpointer. This means:

- A chapter that fails mid-pipeline can be resumed from the last successful node — not restarted from scratch
- The full revision history of every chapter is recoverable for debugging
- The human review queue shows exactly what state the chapter was in when it escalated

**Development:** `MemorySaver()` (in-memory, lost on restart)
**Production:** `SqliteSaver` or `AsyncPostgresSaver`

---

## 6. Revision Loop Behaviour

### Fact revision loop

```
Writer produces draft
  │
  ▼
Fact-checker annotates claims
  │
  ├─ All claims verified → proceed
  │
  └─ Flagged claims exist
        │
        ├─ revision_count < 3 → send back to writer WITH annotations
        │     Writer rewrites flagged sections only
        │     revision_count += 1
        │
        └─ revision_count ≥ 3 → escalate to human review
```

The writer agent on a revision run receives a structured diff — not a free-form instruction. It receives the original draft, the exact claims that were flagged, the retrieved counter-evidence (if any), and instructions to rewrite only flagged lines. This scoped revision prevents good content from being destroyed when only a few claims need fixing.

### Consistency revision loop

```
Fact-checked draft enters consistency node
  │
  ▼
Consistency agent diffs draft against ledger
  │
  ├─ No critical conflicts → commit new definitions to ledger, proceed
  │
  └─ Critical conflicts found
        │
        ├─ revision_count < 2 → send back to writer WITH flags
        │     Writer resolves conflicts (align with ledger definition OR
        │     propose new ledger entry for human approval)
        │
        └─ revision_count ≥ 2 → escalate
```

### Escalation to human review

A chapter escalates when it exhausts its revision budget. The human review node:

1. Pauses the pipeline for that chapter (other chapters continue)
2. Writes the chapter state to a human review queue (a simple database table)
3. Sends a notification (configurable: email, Slack, or console log)
4. Waits for human input — either an approved revised draft, or an override flag

The human can edit the draft directly and resubmit it at any node in the pipeline (e.g., resubmit post-fact-check to skip re-checking).

### Loop guard summary

| Loop | Max retries | On exhaustion |
|---|---|---|
| Fact revision | 3 | Human review |
| Consistency revision | 2 | Human review |
| Style revision | 2 | Pass with warnings (style doesn't block) |

---

## 7. Data Flow & Message Passing

### Per-chapter lifecycle

```
1. Curriculum agent emits: chapter_spec → ChapterState initialised

2. Writer node reads:
   - chapter_spec (from state)
   - ledger_snapshot (pulled fresh at node entry)
   - concept_graph (read-only)
   Writes: state["draft"]

3. Fact-checker node reads:
   - state["draft"]
   - RAG corpus (external)
   Writes: state["fact_annotations"]

4. [Conditional] Writer revision reads:
   - state["draft"]
   - state["fact_annotations"]  ← key: agent sees its own previous output + critique
   Writes: state["draft"] (updated), state["fact_revision_count"] += 1

5. Consistency node reads:
   - state["draft"]
   - ledger (live read with version lock)
   Writes: state["consistency_flags"]
   Side effect: commits new definitions to ledger (if passing)

6. Style node reads:
   - state["draft"]
   - style_spec (from curriculum agent output)
   Writes: state["style_score"], state["style_issues"]

7. Chapter approved:
   - state["approved"] = True
   - Chapter persisted to output store
```

### Parallel chapter execution

LangGraph's `Send` API fans out chapters in parallel. Each chapter has its own `ChapterState` and its own revision counters. They share only the Knowledge Ledger — all other state is isolated per chapter.

```python
# In the curriculum_to_chapters node:
def fan_out(state: BookState) -> list[Send]:
    return [
        Send("chapter_pipeline", ChapterState(
            chapter_id=ch["id"],
            book_id=state["book_id"],
            spec=ch,
            ...defaults...
        ))
        for ch in state["curriculum"]["chapters"]
    ]
```

### Ledger interaction pattern

```
Agent wants to USE a term already defined:
  → query ledger by embedding similarity
  → if found: use the canonical definition, do not redefine
  → if not found: write a new definition, flag it as introduced-here

Agent wants to DEFINE a new term:
  → query ledger first (prevent duplicates)
  → if similar term exists: resolve conflict before writing
  → if genuinely new: write definition, commit to ledger after approval

Consistency agent after chapter passes:
  → open transaction
  → insert all new terms, symbols, examples from the chapter
  → insert all verified claims
  → commit with chapter_id and timestamp
  → if transaction fails: chapter is NOT approved (re-check required)
```

---

## 8. Project Folder Structure

```
textbook_author/
│
├── src/
│   ├── state.py                  # ChapterState, BookState TypedDicts
│   ├── graph.py                  # LangGraph graph definition + compile
│   │
│   ├── nodes/
│   │   ├── __init__.py
│   │   ├── curriculum.py         # Curriculum agent node
│   │   ├── writer.py             # Writer node (initial + revision variants)
│   │   ├── fact_checker.py       # Fact-checker node
│   │   ├── consistency.py        # Consistency node + ledger commit
│   │   ├── style.py              # Style node
│   │   ├── assembler.py          # Final assembly node
│   │   └── human_review.py       # Escalation + pause/resume
│   │
│   ├── ledger/
│   │   ├── __init__.py
│   │   ├── schema.py             # SQLite table definitions (SQLAlchemy)
│   │   ├── queries.py            # Read/write helpers (async)
│   │   ├── embeddings.py         # Vector store interface (ChromaDB/Pinecone)
│   │   └── migrations/           # Schema migration scripts
│   │       └── 001_initial.sql
│   │
│   ├── rag/
│   │   ├── __init__.py
│   │   ├── retriever.py          # Three-tier retrieval (local → wiki → web)
│   │   ├── chunker.py            # Document chunking strategy
│   │   ├── indexer.py            # Corpus ingestion + embedding
│   │   └── sources/
│   │       ├── local.py          # Local vector store queries
│   │       ├── wikipedia.py      # Wikipedia API client
│   │       └── web.py            # Web search fallback
│   │
│   ├── output/
│   │   ├── __init__.py
│   │   ├── assembler.py          # Document stitching
│   │   └── exporters/
│   │       ├── markdown.py       # Markdown export
│   │       ├── pdf.py            # PDF via Pandoc + LaTeX
│   │       └── epub.py           # EPUB via Pandoc
│   │
│   └── utils/
│       ├── prompts.py            # All system prompts in one place
│       ├── models.py             # Model selection helpers
│       └── logging.py            # Structured logging
│
├── tests/
│   ├── unit/
│   │   ├── test_ledger.py        # Ledger read/write, conflict detection
│   │   ├── test_state.py         # State transitions
│   │   └── test_routing.py       # Conditional edge logic
│   ├── integration/
│   │   ├── test_pipeline.py      # End-to-end single chapter
│   │   └── test_parallel.py      # Parallel chapters + ledger locking
│   └── fixtures/
│       └── sample_specs.py       # Test chapter specs
│
├── data/
│   ├── corpus/                   # Local RAG documents (gitignored if large)
│   │   └── README.md             # Instructions to populate corpus
│   └── seeds/                    # Example curricula for testing
│       └── ml_intro_curriculum.json
│
├── output/                       # Generated textbooks land here (gitignored)
│
├── scripts/
│   ├── ingest_corpus.py          # Index documents into local vector store
│   ├── run_phase1.py             # Phase 1 smoke test
│   └── inspect_ledger.py         # CLI tool to browse ledger state
│
├── main.py                       # Entry point
├── config.py                     # Configuration + env var loading
├── requirements.txt
├── pyproject.toml
├── .env.example
└── README.md
```

---

## 9. Tech Stack

### Core

| Component | Technology | Why |
|---|---|---|
| LLM | Groq free tier (Llama 3.3, Llama 3.1) | Zero cost; Groq's inference hardware is extremely fast; Llama 3.3 70B rivals GPT-4 quality on prose |
| Orchestration | LangGraph 0.2+ | Stateful graphs, conditional edges, built-in checkpointing, `Send` API for parallelism |
| Async runtime | Python `asyncio` | Non-blocking LLM calls; required for parallel chapter execution |

### Groq model selection

| Agent | Model | Reason |
|---|---|---|
| Curriculum | `llama-3.3-70b-versatile` | Complex planning; needs strongest reasoning |
| Writer | `llama-3.3-70b-versatile` | Prose quality is the core product |
| Fact-checker | `llama-3.1-8b-instant` | Runs on every claim — speed and rate limit budget matter |
| Consistency | `llama-3.1-8b-instant` | Structural diff task, not generation |
| Style | `llama-3.1-8b-instant` | Pattern matching — lightweight model is fine |
| Assembler | `llama-3.3-70b-versatile` | Document assembly needs coherent output |

### Groq free tier limits (as of 2025)

| Model | Requests/min | Tokens/min | Tokens/day |
|---|---|---|---|
| `llama-3.3-70b-versatile` | 30 | 6,000 | 100,000 |
| `llama-3.1-8b-instant` | 30 | 20,000 | 500,000 |

**What this means for your pipeline:** The 70B model's 6,000 tokens/min limit is the binding constraint. A typical chapter draft is ~2,000 tokens of output. At 30 req/min you can run roughly 3 writer agents in parallel before hitting the rate limit. For development, run chapters sequentially. Add `asyncio.sleep(2)` between 70B calls if you hit `429` errors.

### LangChain integration

```python
from langchain_groq import ChatGroq

# High-quality agents (curriculum, writer, assembler)
strong_llm = ChatGroq(
    model="llama-3.3-70b-versatile",
    api_key=settings.groq_api_key,
    temperature=0.7,
    max_tokens=4096
)

# Fast agents (fact-checker, consistency, style)
fast_llm = ChatGroq(
    model="llama-3.1-8b-instant",
    api_key=settings.groq_api_key,
    temperature=0.1,   # low temp for checking tasks
    max_tokens=2048
)
```

### Storage

| Store | Dev | Production | What |
|---|---|---|---|
| Relational (ledger) | SQLite + `aiosqlite` | PostgreSQL + `asyncpg` | Terms, symbols, claims, examples |
| Vector (similarity) | ChromaDB (local) | Pinecone | Term embeddings for fuzzy matching |
| State (checkpointing) | `MemorySaver` | `AsyncPostgresSaver` | LangGraph checkpoint history |
| Documents | Local filesystem | S3 / GCS | Corpus, generated chapters |

### RAG & embeddings

| Component | Choice | Notes |
|---|---|---|
| Embedding model | `all-MiniLM-L6-v2` (sentence-transformers) | Free, local, no API key needed; 80MB download |
| Chunk size | 512 tokens, 64 overlap | Sentence-level for fact-checking; smaller = more precise citation |
| Similarity threshold | 0.92 for term dedup, 0.70 for fact verification | Tunable per domain |

Install: `pip install sentence-transformers`

```python
from sentence_transformers import SentenceTransformer
embedder = SentenceTransformer("all-MiniLM-L6-v2")  # downloads once, cached locally
```

### Output

| Format | Tool |
|---|---|
| PDF | Pandoc → LaTeX (`pdflatex` or `xelatex` for Unicode) |
| EPUB | Pandoc |
| Markdown | Direct write (no tool needed) |
| Diagrams | Matplotlib (technical/math), DALL-E / SD (conceptual illustrations) |

---

## 10. Database Schema

### Knowledge Ledger tables

```sql
-- Chapters
CREATE TABLE chapters (
    id TEXT PRIMARY KEY,
    book_id TEXT NOT NULL,
    title TEXT NOT NULL,
    order_index INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',  -- pending | in_progress | approved | escalated
    revision_count INTEGER DEFAULT 0,
    approved_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Terms defined in each chapter
CREATE TABLE terms (
    id TEXT PRIMARY KEY,
    chapter_id TEXT REFERENCES chapters(id),
    canonical_name TEXT NOT NULL,
    definition TEXT NOT NULL,
    aliases TEXT,                 -- JSON array of alternative names
    embedding_id TEXT,            -- reference to vector store entry
    superseded BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Symbols introduced in each chapter
CREATE TABLE symbols (
    id TEXT PRIMARY KEY,
    chapter_id TEXT REFERENCES chapters(id),
    symbol TEXT NOT NULL,
    meaning TEXT NOT NULL,
    domain TEXT,                  -- e.g. "linear_algebra", "probability"
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Factual claims verified by fact-checker
CREATE TABLE claims (
    id TEXT PRIMARY KEY,
    chapter_id TEXT REFERENCES chapters(id),
    statement TEXT NOT NULL,
    citation_url TEXT,
    source TEXT,                  -- "local_corpus" | "wikipedia" | "web"
    confidence REAL NOT NULL,
    verified BOOLEAN NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Examples used in each chapter
CREATE TABLE examples (
    id TEXT PRIMARY KEY,
    chapter_id TEXT REFERENCES chapters(id),
    description TEXT NOT NULL,
    concept_ids TEXT,             -- JSON array of concept node IDs
    example_type TEXT,            -- "analogy" | "worked_problem" | "case_study"
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Concept dependency graph (produced by curriculum agent)
CREATE TABLE concept_nodes (
    id TEXT PRIMARY KEY,
    book_id TEXT NOT NULL,
    name TEXT NOT NULL,
    chapter_id TEXT,
    bloom_level INTEGER,          -- 1=remember, 2=understand, ... 6=create
    introduced_at_section TEXT
);

CREATE TABLE concept_edges (
    from_concept_id TEXT REFERENCES concept_nodes(id),
    to_concept_id TEXT REFERENCES concept_nodes(id),
    PRIMARY KEY (from_concept_id, to_concept_id)
);

-- Ledger version tracking (for optimistic locking)
CREATE TABLE ledger_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chapter_id TEXT,
    operation TEXT,               -- "commit" | "supersede"
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

---

## 11. Build Phases

### Phase 1 — Skeleton & state (Day 1)
**Goal:** A LangGraph pipeline that runs end-to-end with stub nodes.

- Install LangGraph, `langchain-groq`, `aiosqlite`, `chromadb`, `sentence-transformers`
- Sign up at console.groq.com and add `GROQ_API_KEY` to `.env`
- Define `ChapterState` TypedDict in `src/state.py`
- Define graph with stub nodes (print inputs, return state unchanged)
- Compile and run with hardcoded test data
- **Checkpoint:** `python main.py` prints node transitions for one chapter

### Phase 2 — Knowledge Ledger (Days 2–3)
**Goal:** A working ledger that agents can read from and write to.

- Implement `src/ledger/schema.py` and `src/ledger/queries.py`
- Set up ChromaDB for term embedding similarity
- Wire writer node to query ledger before writing
- Test: run writer on Chapter 1 (no prior ledger state), then Chapter 2 (ledger populated from Ch1)
- **Checkpoint:** Chapter 2 writer correctly reads Chapter 1's terms from the ledger

### Phase 3 — Fact-checker + revision loop (Days 3–4)
**Goal:** Claims are verified against a corpus; unverified claims trigger writer revision.

- Set up local corpus (Wikipedia dumps or a few textbook PDFs)
- Implement `src/rag/retriever.py` with local → web fallback
- Implement `fact_checker.py` node
- Add conditional edge: `route_after_factcheck`
- Add `fact_revision_count` guard to `ChapterState`
- **Checkpoint:** A draft with a deliberately wrong date triggers a revision and gets corrected

### Phase 4 — Consistency + style nodes (Days 4–5)
**Goal:** Cross-chapter conflicts are caught; consistent voice enforced.

- Implement `consistency.py` with ledger diff logic
- Implement ledger commit (atomic, with version bump)
- Add consistency revision loop
- Implement `style.py` (reading level check, passive voice)
- **Checkpoint:** Two parallel chapters that both try to define the same term — one flags a conflict

### Phase 5 — Parallel execution + assembler (Days 6–7)
**Goal:** Multiple chapters run in parallel; output is a complete document.

- Implement `fan_out` using LangGraph `Send` API
- Implement ledger optimistic locking
- Implement `assembler.py`: ToC, glossary, bibliography generation
- Add Pandoc export to PDF
- **Checkpoint:** Full run from user specification to PDF for a 3-chapter test textbook

---

## 12. Configuration Reference

### Getting your Groq API key (free)

1. Go to [console.groq.com](https://console.groq.com)
2. Sign up — no credit card required
3. Go to **API Keys** → **Create API Key**
4. Copy the key into your `.env` file

### `.env.example`

```bash
# Groq (free tier — no credit card needed)
# Get your key at: https://console.groq.com
GROQ_API_KEY=your_groq_api_key_here

# Model selection
# Strong model: planning, writing, assembly
STRONG_MODEL=llama-3.3-70b-versatile
# Fast model: fact-checking, consistency, style
FAST_MODEL=llama-3.1-8b-instant

# Groq rate limit handling
GROQ_STRONG_RPM=30        # requests/min for 70B model
GROQ_FAST_RPM=30          # requests/min for 8B model
GROQ_RETRY_DELAY=2        # seconds to wait on 429 error

# Ledger
LEDGER_DB_PATH=./data/ledger.db

# Vector store (local ChromaDB, free)
CHROMA_PATH=./data/chroma

# Embeddings (local sentence-transformers, free)
EMBEDDING_MODEL=all-MiniLM-L6-v2

# RAG
CORPUS_PATH=./data/corpus
FACT_CHECK_CONFIDENCE_THRESHOLD=0.70
TERM_DEDUP_SIMILARITY_THRESHOLD=0.92

# Pipeline behaviour
MAX_FACT_REVISIONS=3
MAX_CONSISTENCY_REVISIONS=2
MAX_STYLE_REVISIONS=2
MIN_STYLE_SCORE=0.65

# Checkpointing
CHECKPOINT_BACKEND=sqlite
CHECKPOINT_DB_PATH=./data/checkpoints.db

# Output
OUTPUT_DIR=./output
DEFAULT_FORMAT=pdf                                  # "pdf" | "epub" | "markdown"
```

### `config.py` structure

```python
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    # Groq
    groq_api_key: str

    # Models
    strong_model: str = "llama-3.3-70b-versatile"  # curriculum, writer, assembler
    fast_model: str = "llama-3.1-8b-instant"        # fact-checker, consistency, style

    # Rate limiting
    groq_strong_rpm: int = 30
    groq_fast_rpm: int = 30
    groq_retry_delay: float = 2.0

    # Thresholds
    fact_check_confidence_threshold: float = 0.70
    term_dedup_similarity_threshold: float = 0.92

    # Revision budgets
    max_fact_revisions: int = 3
    max_consistency_revisions: int = 2
    max_style_revisions: int = 2
    min_style_score: float = 0.65

    # Paths
    ledger_db_path: str = "./data/ledger.db"
    chroma_path: str = "./data/chroma"
    corpus_path: str = "./data/corpus"
    checkpoint_db_path: str = "./data/checkpoints.db"
    output_dir: str = "./output"
    embedding_model: str = "all-MiniLM-L6-v2"

    class Config:
        env_file = ".env"

settings = Settings()
```

### Rate limit handling utility

Because Groq's free tier enforces requests-per-minute limits, wrap all LLM calls with a retry helper:

```python
import asyncio
from groq import RateLimitError

async def call_with_retry(llm, messages, max_retries=3, delay=2.0):
    for attempt in range(max_retries):
        try:
            return await llm.ainvoke(messages)
        except RateLimitError:
            if attempt == max_retries - 1:
                raise
            wait = delay * (2 ** attempt)   # exponential backoff: 2s, 4s, 8s
            await asyncio.sleep(wait)
```

---

## 13. Key Design Decisions

### Decision 1: TypedDict over Pydantic for ChapterState

LangGraph's checkpointer serialises state to JSON. Pydantic models add validation overhead on every state transition. TypedDict is lighter and serialises cleanly. The trade-off is less runtime validation — mitigated by type hints and unit tests on state transitions.

### Decision 2: Append-only ledger with soft deletes

If a chapter is revised, we never delete its original ledger entries — we mark them `superseded = True`. This makes debugging possible ("why did Chapter 5 flag a conflict?") and preserves the audit trail. The cost is slightly more storage and more complex queries (always filter `superseded = False`).

### Decision 3: Optimistic locking over pessimistic

Pessimistic locking (each chapter acquires a write lock on the ledger before running consistency check) would serialise all chapters through a single bottleneck. Optimistic locking lets chapters run fully in parallel and only checks for conflicts at commit time. The conflict rate in practice is low — most chapters define different terms.

### Decision 4: Three-tier RAG (local → Wikipedia → web)

Hitting the web for every claim would be slow and expensive. Most claims in a textbook are either common knowledge (Wikipedia) or covered in the licensed corpus. Web search is the escape hatch for obscure claims, not the default. This tiered approach reduces fact-check latency from ~5s per claim (web) to ~0.3s (local vector).

### Decision 5: Style failures don't block approval

Factual inaccuracies and cross-chapter contradictions are hard failures — they produce a textbook that is wrong or incoherent. Style issues (passive voice, reading level drift) are soft failures — they produce a textbook that is readable but imperfect. Blocking on style failures would inflate the revision loop budget and delay approval for issues a human editor can fix in post. Style issues are flagged and attached to the chapter as editorial notes, but don't prevent assembly.

### Decision 6: Assembler runs after all chapters are approved

An alternative design assembles chapters as they complete. This is faster to first output but creates problems: the assembler can't generate cross-chapter references until all chapters exist, and ToC generation requires final chapter order which may shift during revisions. Sequential assembly after full approval is slower but correct.

---

## 14. Failure Modes & Mitigations

| Failure | What happens | Mitigation |
|---|---|---|
| Writer produces hallucinated claims repeatedly | Fact revision budget exhausted → escalation | Human review queue; also: lower model temperature on revision runs |
| Two parallel chapters redefine the same term differently | Consistency conflict on whichever commits second | Ledger optimistic locking + atomic commits; first commit wins, second revises |
| RAG corpus doesn't cover the claim | Confidence < threshold → flagged | Web search fallback; if still < threshold, writer is instructed to cite or rephrase |
| Groq rate limit hit (429) mid-pipeline | LLM call fails | Exponential backoff retry helper wrapping all `llm.ainvoke()` calls; max 3 retries |
| LLM API timeout mid-pipeline | Chapter state lost | LangGraph checkpointing — resume from last successful node |
| Concept graph has a cycle (A requires B, B requires A) | Topological sort fails | Curriculum agent is prompted to detect and break cycles; fallback: topological sort raises an explicit error caught before fan-out |
| Style agent scores a genuinely good chapter poorly | Chapter sent to unnecessary revision | Style score threshold is configurable; start at 0.5 and tune upward after observing first few chapters |
| Ledger grows very large (1000+ term textbook) | Embedding similarity queries slow down | Index on `canonical_name`; HNSW index in vector store; query with top-k=5 not exhaustive scan |
| Human review queue accumulates (no one reviewing) | Pipeline stalls for blocked chapters | Timeout after N hours: auto-approve with warning flag; configurable via `HUMAN_REVIEW_TIMEOUT_HOURS` |

---

*Generated for the Multi-Agent Autonomous Textbook Author project.*
*Architecture version: 1.1 — updated to Groq free tier (llama-3.3-70b-versatile + llama-3.1-8b-instant) with local embeddings (all-MiniLM-L6-v2) and ChromaDB. Zero cost to run.*