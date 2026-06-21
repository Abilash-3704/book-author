from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Send

from config import settings
from src.state import BookState, ChapterState
from src.nodes.writer       import writer
from src.nodes.fact_checker import fact_checker
from src.nodes.consistency  import consistency
from src.nodes.style        import style
from src.nodes.curriculum   import curriculum
from src.nodes.assembler    import assembler


# ---------------------------------------------------------------------------
# Human review (stub — Phase 5 stub; will add queue + notification later)
# ---------------------------------------------------------------------------

def human_review(state: ChapterState) -> dict:
    fc  = state["fact_revision_count"]
    cc  = state["consistency_revision_count"]
    flagged_facts  = [a for a in state["fact_annotations"]  if a.get("flagged")]
    critical_flags = [f for f in state["consistency_flags"] if f.get("severity") == "critical"]

    if flagged_facts:
        reason = (
            f"Exhausted {fc} fact-check revision(s). "
            f"Remaining flagged: {'; '.join(a['claim'][:60] for a in flagged_facts)}"
        )
    elif critical_flags:
        reason = (
            f"Exhausted {cc} consistency revision(s). "
            f"Remaining: {'; '.join(f['conflict_type'] for f in critical_flags)}"
        )
    else:
        reason = "Escalated for human review."

    print(f"[human_review] ESCALATED — chapter: {state['chapter_id']}")
    print(f"[human_review] {reason}")
    return {"escalated": True, "escalation_reason": reason, "approved": True}


# ---------------------------------------------------------------------------
# Chapter-level routers
# ---------------------------------------------------------------------------

def route_after_factcheck(state: ChapterState) -> str:
    flagged = [a for a in state["fact_annotations"] if a.get("flagged")]
    if not flagged:
        print(f"[router/fact] all claims verified → consistency")
        return "consistency"

    count = state["fact_revision_count"]
    if count < settings.max_fact_revisions:
        print(f"[router/fact] {len(flagged)} flagged, count={count} → writer")
        return "writer"

    print(f"[router/fact] count={count} exhausted → human_review")
    return "human_review"


def route_after_consistency(state: ChapterState) -> str:
    critical = [f for f in state["consistency_flags"] if f.get("severity") == "critical"]
    if not critical:
        print(f"[router/consistency] no critical flags → style")
        return "style"

    count = state["consistency_revision_count"]
    if count < settings.max_consistency_revisions:
        print(f"[router/consistency] {len(critical)} critical, count={count} → writer")
        return "writer"

    print(f"[router/consistency] count={count} exhausted → human_review")
    return "human_review"


def route_after_style(state: ChapterState) -> str:
    approved  = state.get("approved", False)
    score     = state.get("style_score", 1.0)
    rev_count = state.get("style_revision_count", 0)

    if approved:
        print(f"[router/style] approved=True → END")
        return END

    if rev_count < settings.max_style_revisions:
        print(f"[router/style] score={score} < {settings.min_style_score}, count={rev_count} → writer")
        return "writer"

    print(f"[router/style] budget exhausted → END")
    return END


# ---------------------------------------------------------------------------
# Chapter-level graph (the per-chapter pipeline used by run_chapter)
# ---------------------------------------------------------------------------

def build_chapter_graph():
    builder = StateGraph(ChapterState)

    builder.add_node("writer",       writer)
    builder.add_node("fact_checker", fact_checker)
    builder.add_node("consistency",  consistency)
    builder.add_node("style",        style)
    builder.add_node("human_review", human_review)

    builder.set_entry_point("writer")
    builder.add_edge("writer", "fact_checker")

    builder.add_conditional_edges(
        "fact_checker",
        route_after_factcheck,
        {"consistency": "consistency", "writer": "writer", "human_review": "human_review"},
    )
    builder.add_conditional_edges(
        "consistency",
        route_after_consistency,
        {"style": "style", "writer": "writer", "human_review": "human_review"},
    )
    builder.add_conditional_edges(
        "style",
        route_after_style,
        {END: END, "writer": "writer"},
    )
    builder.add_edge("human_review", END)

    return builder.compile(checkpointer=MemorySaver())


# ---------------------------------------------------------------------------
# Book-level nodes (curriculum → fan_out → run_chapter → assembler)
# ---------------------------------------------------------------------------

def fan_out(state: BookState) -> list[Send]:
    """Conditional edge: dispatches one chapter pipeline per curriculum chapter.

    Each Send is an isolated ChapterState. They share only the ledger (SQLite
    file on disk) — all other state is a separate dict in a separate thread.
    LangGraph's ThreadPoolExecutor runs them concurrently; their outputs are
    merged into BookState via the operator.add reducer on approved_chapters."""
    chapters      = state["curriculum"]["chapters"]
    concept_graph = state["curriculum"].get("concept_graph", {})
    book_id       = state["book_id"]

    return [
        Send("run_chapter", {
            "chapter_id":               ch["id"],
            "book_id":                  book_id,
            "spec":                     ch,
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
        })
        for ch in chapters
    ]


def run_chapter(chapter_state: dict) -> dict:
    """Invoke the full per-chapter pipeline for a single chapter.

    Receives a ChapterState dict from Send. Returns a partial BookState
    dict — just the approved_chapters entry — which LangGraph merges into
    BookState using the operator.add reducer (list concatenation)."""
    chapter_id = chapter_state["chapter_id"]
    title      = chapter_state["spec"]["title"]
    print(f"\n[book] ── Starting chapter: {chapter_id} — {title}")

    result = chapter_graph.invoke(
        chapter_state,
        config={"configurable": {"thread_id": f"chapter_{chapter_id}"}},
    )

    status = "APPROVED" if result.get("approved") and not result.get("escalated") else "ESCALATED"
    print(f"[book] ── Finished chapter: {chapter_id} — {title} [{status}]")

    return {
        "approved_chapters": [{
            "chapter_id":        result["chapter_id"],
            "order_index":       result["spec"].get("order_index", 0),
            "title":             result["spec"]["title"],
            "draft":             result.get("draft", ""),
            "approved":          result.get("approved", False),
            "escalated":         result.get("escalated", False),
            "escalation_reason": result.get("escalation_reason", ""),
        }]
    }


# ---------------------------------------------------------------------------
# Book-level graph
# ---------------------------------------------------------------------------

def build_book_graph():
    builder = StateGraph(BookState)

    builder.add_node("curriculum",  curriculum)
    builder.add_node("run_chapter", run_chapter)
    builder.add_node("assembler",   assembler)

    builder.set_entry_point("curriculum")

    # fan_out returns list[Send] — LangGraph dispatches them in parallel and
    # waits for all run_chapter branches before moving to assembler
    builder.add_conditional_edges("curriculum", fan_out)

    builder.add_edge("run_chapter", "assembler")
    builder.add_edge("assembler",   END)

    return builder.compile(checkpointer=MemorySaver())


# ---------------------------------------------------------------------------
# Compiled graphs — chapter_graph must be created before book_graph
# (run_chapter closes over chapter_graph at call time, not definition time,
# but creating it first makes the dependency explicit)
# ---------------------------------------------------------------------------

chapter_graph = build_chapter_graph()
book_graph    = build_book_graph()

# Legacy alias so existing single-chapter tests still work
graph = chapter_graph
