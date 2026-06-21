"""
Consistency node.

Responsibilities:
  1. Extract terms DEFINED and USED in the draft, plus symbols and examples.
  2. Diff each against the ledger snapshot.
  3. Classify conflicts as critical or warning.
  4. If no critical conflicts: atomically commit new definitions to the ledger.
  5. Return consistency_flags.

Conflict types and severities (from architecture doc):
  term_redefinition  — term defined differently from ledger entry     → critical
  symbol_reuse       — symbol used with a different meaning           → critical
  prereq_missing     — concept used before it was introduced          → critical
  example_repeat     — example used in a previous chapter            → warning
  notation_drift     — notation inconsistent with convention          → warning

Only critical flags trigger a revision loop. Warnings are attached as notes.
The ledger commit is gated: it only fires when there are zero critical flags.
"""
import json
import re

from langchain_core.messages import HumanMessage, SystemMessage

from config import settings
from src.db import get_session, run_async
from src.ledger.queries import (
    LedgerVersionMismatch,
    commit_chapter, ensure_chapter, get_ledger_snapshot,
)
from src.state import ChapterState
from src.utils.models import call_with_retry, get_fast_llm, strip_json_fences

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

_EXTRACT_SYSTEM = (
    "You analyse textbook drafts for consistency checking. "
    "Return a JSON object with four keys — no markdown fences, no prose:\n"
    '  "defined_terms":  [{\"name\": str, \"definition\": str}]  '
    "— terms formally introduced with a definition in THIS chapter\n"
    '  "used_terms":     [str]  '
    "— terms mentioned/used but NOT defined here (should exist from prior chapters)\n"
    '  "symbols":        [{\"symbol\": str, \"meaning\": str}]  '
    "— mathematical or notation symbols introduced in THIS chapter\n"
    '  "examples":       [str]  '
    "— one-line descriptions of concrete examples or analogies used"
)

_EXTRACT_PROMPT = """\
Analyse the following textbook chapter draft.

DRAFT:
{draft}

Extract defined terms, used terms, symbols, and examples.
Return JSON only.
""".strip()


# ---------------------------------------------------------------------------
# Pure conflict-detection (no I/O — easy to unit-test)
# ---------------------------------------------------------------------------

def detect_conflicts(
    defined_terms: list[dict],
    used_terms: list[str],
    symbols: list[dict],
    examples: list[str],
    ledger_snapshot: dict,
) -> list[dict]:
    """Compare extracted chapter content against the ledger snapshot.
    Returns a list of conflict dicts."""
    flags: list[dict] = []

    prior_terms   = {t["name"].lower(): t for t in ledger_snapshot.get("terms",   [])}
    prior_symbols = {s["symbol"]:       s for s in ledger_snapshot.get("symbols", [])}
    prior_examples = [e["description"].lower() for e in ledger_snapshot.get("examples", [])]

    # --- term_redefinition ---------------------------------------------------
    for term in defined_terms:
        key = term["name"].lower()
        if key in prior_terms:
            prior = prior_terms[key]
            flags.append({
                "conflict_type": "term_redefinition",
                "description": (
                    f"'{term['name']}' is defined in this chapter but was already defined "
                    f"in a prior chapter as: \"{prior['definition'][:120]}\""
                ),
                "location": "draft",
                "severity": "critical",
            })

    # --- symbol_reuse -------------------------------------------------------
    for sym in symbols:
        if sym["symbol"] in prior_symbols:
            prior = prior_symbols[sym["symbol"]]
            if prior["meaning"].strip().lower() != sym["meaning"].strip().lower():
                flags.append({
                    "conflict_type": "symbol_reuse",
                    "description": (
                        f"Symbol '{sym['symbol']}' used with meaning '{sym['meaning']}' "
                        f"but the ledger has it as '{prior['meaning']}'"
                    ),
                    "location": "draft",
                    "severity": "critical",
                })

    # --- prereq_missing -----------------------------------------------------
    locally_defined = {t["name"].lower() for t in defined_terms}
    for term_name in used_terms:
        key = term_name.lower()
        if key not in prior_terms and key not in locally_defined:
            flags.append({
                "conflict_type": "prereq_missing",
                "description": (
                    f"Term '{term_name}' is used but has not been defined in this chapter "
                    f"or any prior chapter in the ledger."
                ),
                "location": "draft",
                "severity": "critical",
            })

    # --- example_repeat -----------------------------------------------------
    for example in examples:
        ex_lower = example.lower()
        for prior_ex in prior_examples:
            # Simple substring overlap heuristic — good enough for Phase 4
            words = set(ex_lower.split())
            prior_words = set(prior_ex.split())
            overlap = len(words & prior_words) / max(len(words), 1)
            if overlap > 0.6:
                flags.append({
                    "conflict_type": "example_repeat",
                    "description": f"Example '{example[:80]}' is similar to one used in a prior chapter.",
                    "location": "draft",
                    "severity": "warning",
                })
                break

    return flags


# ---------------------------------------------------------------------------
# LLM extraction helper
# ---------------------------------------------------------------------------

def _extract_content(llm, draft: str) -> dict:
    messages = [
        SystemMessage(content=_EXTRACT_SYSTEM),
        HumanMessage(content=_EXTRACT_PROMPT.format(draft=draft[:4000])),
    ]
    resp = call_with_retry(llm, messages)
    raw = strip_json_fences(resp.content)
    try:
        data = json.loads(raw)
        return {
            "defined_terms": data.get("defined_terms", []),
            "used_terms":    data.get("used_terms",    []),
            "symbols":       data.get("symbols",       []),
            "examples":      data.get("examples",      []),
        }
    except (json.JSONDecodeError, AttributeError):
        # Regex fallback: at least recover defined_terms
        print(f"[consistency] WARNING: JSON parse failed, using regex fallback")
        names = re.findall(r'"name"\s*:\s*"([^"]+)"', raw)
        defs  = re.findall(r'"definition"\s*:\s*"([^"]+)"', raw)
        defined = [{"name": n, "definition": d} for n, d in zip(names, defs)]
        return {"defined_terms": defined, "used_terms": [], "symbols": [], "examples": []}


# ---------------------------------------------------------------------------
# Node
# ---------------------------------------------------------------------------

def consistency(state: ChapterState) -> dict:
    chapter_id = state["chapter_id"]
    draft      = state["draft"]
    spec       = state["spec"]

    print(f"[consistency] running for chapter: {chapter_id}")

    if not draft.strip():
        print(f"[consistency] draft is empty — skipping")
        return {"consistency_flags": []}

    # Fetch a fresh ledger snapshot (may have been updated by chapters running
    # in parallel — version is used for optimistic locking at commit time)
    async def _fetch_snapshot():
        async with get_session() as session:
            return await get_ledger_snapshot(session, chapter_id)

    snapshot = run_async(_fetch_snapshot())

    # Extract content from draft
    llm     = get_fast_llm()
    content = _extract_content(llm, draft)

    print(
        f"[consistency] extracted: "
        f"{len(content['defined_terms'])} defined terms, "
        f"{len(content['used_terms'])} used terms, "
        f"{len(content['symbols'])} symbols, "
        f"{len(content['examples'])} examples"
    )

    # Detect conflicts
    flags    = detect_conflicts(
        content["defined_terms"],
        content["used_terms"],
        content["symbols"],
        content["examples"],
        snapshot,
    )
    critical = [f for f in flags if f["severity"] == "critical"]
    warnings = [f for f in flags if f["severity"] == "warning"]
    print(f"[consistency] {len(critical)} critical, {len(warnings)} warning(s)")
    for f in flags:
        print(f"  [{f['severity'].upper()}] {f['conflict_type']}: {f['description'][:100]}")

    # -----------------------------------------------------------------------
    # Atomic ledger commit — only if zero critical conflicts
    # Uses optimistic locking: if another chapter committed between our
    # snapshot and our commit attempt, we re-fetch, re-check, and retry.
    # -----------------------------------------------------------------------
    if not critical:
        print(f"[consistency] no critical conflicts — committing to ledger")

        # Verified claims from fact_annotations (computed once, outside retry)
        verified_claims = [
            {
                "statement":    a["claim"],
                "citation_url": a.get("citation", ""),
                "confidence":   a.get("confidence", 0.0),
                "verified":     a.get("verified", True),
                "source":       a.get("source", ""),
            }
            for a in state.get("fact_annotations", [])
            if a.get("verified")
        ]

        for attempt in range(settings.max_commit_retries):
            # Filter to terms/symbols not already in the current snapshot
            prior_term_names   = {t["name"].lower() for t in snapshot.get("terms",   [])}
            prior_symbol_names = {s["symbol"]       for s in snapshot.get("symbols", [])}
            new_terms   = [t for t in content["defined_terms"] if t["name"].lower() not in prior_term_names]
            new_symbols = [s for s in content["symbols"]       if s["symbol"]       not in prior_symbol_names]
            new_examples = [{"description": ex} for ex in content["examples"]]

            snap_version = snapshot.get("version")

            async def _do_commit(sv=snap_version, nt=new_terms, ns=new_symbols,
                                  nc=verified_claims, ne=new_examples):
                async with get_session() as session:
                    async with session.begin():
                        await ensure_chapter(
                            session,
                            chapter_id,
                            spec.get("book_id", state["book_id"]),
                            spec.get("title", chapter_id),
                        )
                        await commit_chapter(
                            session, chapter_id,
                            terms=nt, symbols=ns, claims=nc, examples=ne,
                            snapshot_version=sv,
                        )

            try:
                run_async(_do_commit())
                print(
                    f"[consistency] committed {len(new_terms)} term(s), "
                    f"{len(new_symbols)} symbol(s), "
                    f"{len(verified_claims)} claim(s), "
                    f"{len(new_examples)} example(s)"
                )
                break  # success

            except LedgerVersionMismatch as exc:
                print(
                    f"[consistency] ledger updated concurrently "
                    f"(attempt {attempt + 1}/{settings.max_commit_retries}) — re-checking"
                )
                if attempt == settings.max_commit_retries - 1:
                    # Retries exhausted — surface as a critical flag
                    flags.append({
                        "conflict_type": "ledger_conflict",
                        "description":   str(exc),
                        "location":      "commit",
                        "severity":      "critical",
                    })
                    return {"consistency_flags": flags}

                # Re-fetch snapshot and re-run conflict detection on the delta
                snapshot = run_async(_fetch_snapshot())
                delta_flags = detect_conflicts(
                    content["defined_terms"],
                    content["used_terms"],
                    content["symbols"],
                    content["examples"],
                    snapshot,
                )
                if any(f["severity"] == "critical" for f in delta_flags):
                    print(f"[consistency] new conflicts found after ledger update — returning flags")
                    return {"consistency_flags": delta_flags}
                # No new conflicts; loop continues with updated snapshot

    return {"consistency_flags": flags}
