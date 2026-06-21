"""
FastAPI server — orchestrates the pipeline manually so we can stream
per-node progress events for each chapter via SSE.

SSE event shapes:
  {"type": "curriculum",   "chapters": [{"id", "title"}]}
  {"type": "chapter_node", "chapter_id", "node": writer|fact_checker|consistency|style|human_review,
                           + node-specific fields (revision, flagged, critical, score)}
  {"type": "chapter_done", "chapter_id", "title", "status": approved|escalated}
  {"type": "assembling"}
  {"type": "complete",     "markdown": str}
  {"type": "error",        "message": str}
"""
import asyncio
import json
import os
import queue
import re
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, field_validator

from config import settings
from src.graph import chapter_graph
from src.ledger.schema import init_db, make_engine
from src.nodes.assembler import assembler as assembler_node
from src.nodes.curriculum import curriculum as curriculum_node
from src.state import BookState

app = FastAPI(title="Textbook Author API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["POST", "GET", "OPTIONS"],
    allow_headers=["*"],
)


class BookSpec(BaseModel):
    topic: str
    audience: str
    depth: str
    chapter_count: int = 3

    @field_validator("chapter_count")
    @classmethod
    def _cap_chapters(cls, v: int) -> int:
        return max(1, min(v, 10))


def _slug(topic: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", topic.lower())[:24] + "_" + uuid.uuid4().hex[:6]


async def _init_db() -> None:
    os.makedirs(os.path.dirname(settings.ledger_db_path), exist_ok=True)
    engine = make_engine(settings.ledger_db_path)
    await init_db(engine)
    await engine.dispose()


def _run_one_chapter(
    ch_spec: dict,
    book_id: str,
    concept_graph: dict,
    event_q: "queue.Queue[str | None]",
    results: list,
    lock: threading.Lock,
) -> None:
    """Run a single chapter through chapter_graph.stream(), emitting one
    chapter_node event per node that completes. Thread-safe — multiple
    chapters call this concurrently."""
    chapter_id  = ch_spec["id"]
    writer_calls = 0

    chapter_state = {
        "chapter_id":               chapter_id,
        "book_id":                  book_id,
        "spec":                     ch_spec,
        "draft":                    "",
        "fact_annotations":         [],
        "consistency_flags":        [],
        "style_score":              0.0,
        "style_issues":             [],
        "fact_revision_count":      0,
        "consistency_revision_count": 0,
        "style_revision_count":     0,
        "ledger_snapshot":          {},
        "concept_graph":            concept_graph,
        "approved":                 False,
        "escalated":                False,
        "escalation_reason":        "",
    }
    config = {"configurable": {"thread_id": f"chapter_{chapter_id}"}}

    try:
        for step in chapter_graph.stream(chapter_state, config):
            node_name = next(iter(step))
            update    = step[node_name] or {}

            payload: dict = {"type": "chapter_node", "chapter_id": chapter_id, "node": node_name}

            if node_name == "writer":
                payload["revision"] = writer_calls
                writer_calls += 1

            elif node_name == "fact_checker":
                annotations     = update.get("fact_annotations", [])
                payload["total"]   = len(annotations)
                payload["flagged"] = sum(1 for a in annotations if a.get("flagged"))

            elif node_name == "consistency":
                flags              = update.get("consistency_flags", [])
                payload["critical"] = sum(1 for f in flags if f.get("severity") == "critical")
                payload["warnings"] = sum(1 for f in flags if f.get("severity") == "warning")

            elif node_name == "style":
                payload["score"] = round(float(update.get("style_score", 0.0)), 2)

            event_q.put(json.dumps(payload))

        # Retrieve final accumulated state from the checkpointer
        final  = chapter_graph.get_state(config).values
        status = "escalated" if final.get("escalated") else "approved"

        event_q.put(json.dumps({
            "type":       "chapter_done",
            "chapter_id": chapter_id,
            "title":      ch_spec["title"],
            "status":     status,
        }))

        with lock:
            results.append({
                "chapter_id":        chapter_id,
                "order_index":       ch_spec.get("order_index", 0),
                "title":             ch_spec["title"],
                "draft":             final.get("draft", ""),
                "approved":          final.get("approved", False),
                "escalated":         final.get("escalated", False),
                "escalation_reason": final.get("escalation_reason", ""),
            })

    except Exception as exc:
        event_q.put(json.dumps({
            "type":       "chapter_done",
            "chapter_id": chapter_id,
            "title":      ch_spec.get("title", chapter_id),
            "status":     "error",
            "error":      str(exc),
        }))


def _run_pipeline(spec: BookSpec, event_q: "queue.Queue[str | None]") -> None:
    """Full pipeline in a background thread. Emits SSE events onto event_q;
    ends with a None sentinel so the async generator knows to close."""
    try:
        asyncio.run(_init_db())

        book_id = _slug(spec.topic)

        initial: BookState = {
            "book_id":           book_id,
            "spec": {
                "topic":         spec.topic,
                "audience":      spec.audience,
                "depth":         spec.depth,
                "chapter_count": spec.chapter_count,
            },
            "curriculum":        {},
            "chapter_ids":       [],
            "approved_chapters": [],
            "output_path":       "",
        }

        # ── 1. Curriculum ────────────────────────────────────────────────
        curriculum_out = curriculum_node(initial)
        initial        = {**initial, **curriculum_out}
        chapters       = initial["curriculum"]["chapters"]
        concept_graph  = initial["curriculum"].get("concept_graph", {})

        event_q.put(json.dumps({
            "type":     "curriculum",
            "chapters": [{"id": c["id"], "title": c["title"]} for c in chapters],
        }))

        # ── 2. Chapters in parallel ──────────────────────────────────────
        approved_chapters: list[dict] = []
        lock = threading.Lock()

        with ThreadPoolExecutor(max_workers=max(len(chapters), 1)) as pool:
            futures = {
                pool.submit(
                    _run_one_chapter,
                    ch, book_id, concept_graph, event_q, approved_chapters, lock,
                ): ch
                for ch in chapters
            }
            for future in as_completed(futures):
                future.result()  # re-raise if the thread itself crashed

        # ── 3. Assembler ─────────────────────────────────────────────────
        event_q.put(json.dumps({"type": "assembling"}))

        final_book: BookState = {
            **initial,
            "approved_chapters": approved_chapters,
            "output_path":       "",
        }
        assembler_out = assembler_node(final_book)
        output_path   = assembler_out.get("output_path", "")

        markdown = ""
        if output_path and os.path.exists(output_path):
            with open(output_path, encoding="utf-8") as fh:
                markdown = fh.read()

        event_q.put(json.dumps({"type": "complete", "markdown": markdown}))

    except Exception as exc:
        event_q.put(json.dumps({"type": "error", "message": str(exc)}))
    finally:
        event_q.put(None)


async def _sse_stream(event_q: "queue.Queue[str | None]"):
    loop = asyncio.get_event_loop()
    while True:
        item: str | None = await loop.run_in_executor(None, event_q.get)
        if item is None:
            break
        yield f"data: {item}\n\n"


@app.post("/generate")
async def generate(spec: BookSpec) -> StreamingResponse:
    event_q: "queue.Queue[str | None]" = queue.Queue()
    threading.Thread(
        target=_run_pipeline,
        args=(spec, event_q),
        daemon=True,
        name=f"pipeline-{spec.topic[:20]}",
    ).start()

    return StreamingResponse(
        _sse_stream(event_q),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
