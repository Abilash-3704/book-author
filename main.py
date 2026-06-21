"""
Phase 5 end-to-end test — 3 chapters in parallel.

Runs a short Python programming textbook:
  ch_001  Variables & Types
  ch_002  Control Flow
  ch_003  Functions

All three chapters run through the full pipeline in parallel via LangGraph's
Send API. The assembler stitches the approved drafts, glossary, and
bibliography into output/python_intro_v1.md. The final Markdown is printed
at the end.
"""
import asyncio
import os

from config import settings
from src.graph import book_graph
from src.ledger.schema import init_db, make_engine
from src.state import BookState

_SEP = "=" * 64


async def _init_db() -> None:
    """Create all tables (idempotent). Must run before any parallel chapters."""
    os.makedirs(os.path.dirname(settings.ledger_db_path), exist_ok=True)
    engine = make_engine(settings.ledger_db_path)
    await init_db(engine)
    await engine.dispose()


def main() -> None:
    os.makedirs("./output", exist_ok=True)
    asyncio.run(_init_db())

    initial: BookState = {
        "book_id": "python_intro_v1",
        "spec": {
            "topic":         "Introduction to Python Programming",
            "audience":      "First-year CS students with no prior programming experience",
            "depth":         "Conceptual with worked examples; avoid advanced computer science theory",
            "chapter_count": 3,
        },
        "curriculum":        {},
        "chapter_ids":       [],
        "approved_chapters": [],
        "output_path":       "",
    }

    config = {"configurable": {"thread_id": "book_python_intro_v1"}}

    print(_SEP)
    print(f"Book:     {initial['spec']['topic']}")
    print(f"Audience: {initial['spec']['audience']}")
    print(_SEP)

    for step in book_graph.stream(initial, config):
        node_name = next(iter(step))
        update    = step[node_name] or {}

        if node_name == "curriculum":
            chapters = update.get("curriculum", {}).get("chapters", [])
            print(f"\n>>> [curriculum] {len(chapters)} chapter(s) planned:")
            for ch in chapters:
                print(f"    {ch['id']}: {ch['title']}")

        elif node_name == "run_chapter":
            for ch in update.get("approved_chapters", []):
                status = "APPROVED" if ch.get("approved") and not ch.get("escalated") else "ESCALATED"
                draft  = ch.get("draft", "")
                print(f"\n>>> [{ch['chapter_id']}] {ch['title']} — {status}")
                if draft:
                    preview = draft[:250].replace("\n", " ")
                    print(f"    {preview}…")

        elif node_name == "assembler":
            path = update.get("output_path", "")
            print(f"\n>>> [assembler] Output written → {path}")

    # Print the final document
    final  = book_graph.get_state(config)
    output = final.values.get("output_path", "")
    if output and os.path.exists(output):
        print(f"\n{_SEP}")
        print(f"FINAL DOCUMENT — {output}")
        print(_SEP)
        with open(output, encoding="utf-8") as fh:
            print(fh.read())
    else:
        print(f"\n[main] Output file not found at: {output!r}")


if __name__ == "__main__":
    main()
