"""
Writer node — initial draft and fact-revision rewrites.

Mode detection:
    fact_annotations is empty          → initial write (ledger snapshot fetched fresh)
    fact_annotations has flagged items → revision (rewrite flagged sections only)

fact_revision_count is incremented on every revision so the router can
enforce the max-retry budget.
"""
from langchain_core.messages import HumanMessage, SystemMessage

from config import settings
from src.db import get_session, run_async
from src.ledger.queries import get_ledger_snapshot
from src.state import ChapterState
from src.utils.models import call_with_retry, get_strong_llm

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

_SYSTEM_INITIAL = (
    "You are a university textbook author. Write clearly and precisely for the "
    "stated audience. Every claim about dates, inventors, or statistics must be "
    "specific (include the year and who). Introduce all concepts before using them."
)

_INITIAL_PROMPT = """\
Write a 3–4 paragraph section for the following textbook chapter.

Chapter title: {title}
Audience: {audience}
Learning objectives:
{objectives}
Concepts to cover: {concepts}
Terms already defined in earlier chapters (do not redefine): {prior_terms}

{deliberate}

Include specific factual claims: named inventors, publication years, theorem names.
""".strip()

_SYSTEM_REVISION = (
    "You are a textbook author revising your own draft. "
    "Fix ONLY the flagged sections. Keep all other content exactly as written."
)

_FACT_REVISION_PROMPT = """\
ORIGINAL DRAFT:
{draft}

FACTUAL ISSUES TO FIX:
{issues}

For each flagged claim: either correct it with the accurate information, or
rephrase it qualitatively (remove the specific date/name if you cannot confirm it).
Rewrite only the flagged sections. Output the complete revised draft.
""".strip()

_CONSISTENCY_REVISION_PROMPT = """\
ORIGINAL DRAFT:
{draft}

CONSISTENCY ISSUES TO FIX:
{issues}

Guidelines:
- term_redefinition: remove your definition. Instead reference the prior chapter's
  definition with phrasing like "As established earlier, [term] refers to..."
- symbol_reuse: rename your symbol to avoid the conflict, or align with the
  established meaning.
- prereq_missing: either add a brief introduction of the missing concept, or
  add a note "[PREREQ: concept_name]" for the assembler to resolve.

Rewrite only the affected sections. Output the complete revised draft.
""".strip()

_STYLE_REVISION_PROMPT = """\
ORIGINAL DRAFT:
{draft}

STYLE ISSUES TO FIX:
{issues}

Guidelines:
- sentence_length: break long sentences into two shorter ones. Aim for 15–22 words each.
- passive_voice: convert passive constructions to active voice where natural.
  Example: "was introduced by X" → "X introduced"
- person_consistency: choose either "you" or "one" and use it throughout.

Rewrite the draft with these corrections. Output the complete revised draft.
""".strip()


# ---------------------------------------------------------------------------
# Node
# ---------------------------------------------------------------------------

def writer(state: ChapterState) -> dict:
    chapter_id = state["chapter_id"]
    spec       = state["spec"]
    llm        = get_strong_llm()

    flagged_facts    = [a for a in state["fact_annotations"]    if a.get("flagged")]
    critical_consist = [f for f in state["consistency_flags"]   if f.get("severity") == "critical"]
    style_issues     = state.get("style_issues", [])
    style_score      = state.get("style_score", 0.0)

    # Priority: fact → consistency → style → initial
    if flagged_facts:
        # -----------------------------------------------------------------------
        # FACT REVISION
        # -----------------------------------------------------------------------
        rev_num = state["fact_revision_count"] + 1
        print(f"[writer] FACT REVISION {rev_num} for chapter: {chapter_id}")
        issues = "\n".join(
            f"- Claim: \"{a['claim']}\" — {a.get('explanation', 'could not be verified')}"
            for a in flagged_facts
        )
        resp = call_with_retry(llm, [
            SystemMessage(content=_SYSTEM_REVISION),
            HumanMessage(content=_FACT_REVISION_PROMPT.format(
                draft=state["draft"], issues=issues,
            )),
        ])
        return {"draft": resp.content, "fact_revision_count": rev_num}

    if critical_consist:
        # -----------------------------------------------------------------------
        # CONSISTENCY REVISION
        # -----------------------------------------------------------------------
        rev_num = state["consistency_revision_count"] + 1
        print(f"[writer] CONSISTENCY REVISION {rev_num} for chapter: {chapter_id}")
        issues = "\n".join(
            f"- [{f['conflict_type']}] {f['description']}"
            for f in critical_consist
        )
        resp = call_with_retry(llm, [
            SystemMessage(content=_SYSTEM_REVISION),
            HumanMessage(content=_CONSISTENCY_REVISION_PROMPT.format(
                draft=state["draft"], issues=issues,
            )),
        ])
        return {"draft": resp.content, "consistency_revision_count": rev_num}

    if style_issues and 0 < style_score < settings.min_style_score:
        # -----------------------------------------------------------------------
        # STYLE REVISION
        # -----------------------------------------------------------------------
        rev_num = state["style_revision_count"] + 1
        print(f"[writer] STYLE REVISION {rev_num} for chapter: {chapter_id}")
        issues = "\n".join(f"- [{i['type']}] {i['detail']}" for i in style_issues)
        resp = call_with_retry(llm, [
            SystemMessage(content=_SYSTEM_REVISION),
            HumanMessage(content=_STYLE_REVISION_PROMPT.format(
                draft=state["draft"], issues=issues,
            )),
        ])
        return {"draft": resp.content, "style_revision_count": rev_num}

    # -----------------------------------------------------------------------
    # INITIAL WRITE
    # -----------------------------------------------------------------------
    print(f"[writer] INITIAL WRITE for chapter: {chapter_id}")

    async def _fetch():
        async with get_session() as session:
            return await get_ledger_snapshot(session, chapter_id)

    snapshot = run_async(_fetch())
    prior_terms = ", ".join(t["name"] for t in snapshot.get("terms", [])) or "none"
    n_examples = len(snapshot.get("examples", []))
    print(f"[writer] Ledger has {len(snapshot.get('terms', []))} terms, {n_examples} examples")

    # Allow the caller to inject deliberately wrong claims for testing
    deliberate_errors = spec.get("deliberate_errors", [])
    deliberate = ""
    if deliberate_errors:
        joined = "; ".join(f'"{e}"' for e in deliberate_errors)
        deliberate = f"IMPORTANT — you MUST include these exact statements verbatim: {joined}"

    messages = [
        SystemMessage(content=_SYSTEM_INITIAL),
        HumanMessage(content=_INITIAL_PROMPT.format(
            title=spec.get("title", ""),
            audience=spec.get("audience", "general audience"),
            objectives="\n".join(f"  - {o}" for o in spec.get("objectives", [])),
            concepts=", ".join(spec.get("concepts", [])),
            prior_terms=prior_terms,
            deliberate=deliberate,
        )),
    ]
    resp = call_with_retry(llm, messages)
    return {
        "draft": resp.content,
        "ledger_snapshot": snapshot,
    }
