"""
Fact-checker node.

Pipeline per call:
  1. Extract specific factual claims from the draft (fast LLM, JSON output)
  2. For each claim: retrieve reference content (three-tier retriever)
  3. For each claim: ask fast LLM whether the retrieved content confirms it
  4. Build fact_annotations list — flagged=True if unverified or low confidence

A claim is flagged when:
  - No reference content could be found (Tier 3), OR
  - Retrieved content contradicts it (verified=False), OR
  - Confidence < FACT_CHECK_CONFIDENCE_THRESHOLD
"""
import json
import re

from langchain_core.messages import HumanMessage, SystemMessage

from config import settings
from src.rag.retriever import retrieve_for_claim
from src.state import ChapterState
from src.utils.models import call_with_retry, get_fast_llm, strip_json_fences

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

_EXTRACT_SYSTEM = (
    "You extract specific factual claims from text. "
    "A claim MUST be a complete sentence stating a verifiable fact: "
    "who invented/discovered/published what, and when. "
    "SKIP general definitions, analogies, and explanatory prose. "
    "For EACH claim also include a 2-4 word Wikipedia article title to verify it against. "
    "Return a JSON array only — no markdown fences, no extra text. "
    "Max 8 claims. If there are none, return []. "
    'Example: [{"claim": "SVMs were introduced by Vapnik in 1992", "search": "support vector machine"}]'
)

_EXTRACT_PROMPT = """\
Extract specific factual claims (invented-by, publication year, named theorem).
Skip definitions and explanations. Return JSON array, max 8 items, or [].

TEXT:
{draft}
""".strip()

_VERIFY_SYSTEM = (
    "You verify whether a reference passage confirms, contradicts, or "
    "doesn't address a specific claim. "
    "Return JSON only — no markdown, no prose."
)

_VERIFY_PROMPT = """\
Claim: "{claim}"

Reference content:
{content}

Does the reference confirm, contradict, or not address the claim?
Return JSON: {{"verified": true/false, "confidence": 0.0-1.0, "explanation": "one sentence"}}

Rules:
- verified=true only if reference directly confirms the claim
- verified=false if reference contradicts it
- confidence=0.4 if reference doesn't address it
- confidence reflects how strongly the reference supports your verdict
""".strip()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_EXTRACT_MAX_TOKENS = 4096  # higher budget: truncated JSON causes false passes


def _extract_claims(draft: str) -> list[dict]:
    """Return list of {claim, search} dicts. Uses regex fallback on truncated JSON."""
    extraction_llm = get_fast_llm(max_tokens=_EXTRACT_MAX_TOKENS)
    messages = [
        SystemMessage(content=_EXTRACT_SYSTEM),
        HumanMessage(content=_EXTRACT_PROMPT.format(draft=draft)),
    ]
    resp = call_with_retry(extraction_llm, messages)
    raw = strip_json_fences(resp.content)

    # Primary: full JSON parse
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [
                {"claim": item["claim"], "search": item.get("search", item["claim"][:40])}
                for item in parsed
                if isinstance(item, dict) and "claim" in item
            ]
    except (json.JSONDecodeError, KeyError, TypeError):
        pass

    # Fallback: regex scan for complete claim objects (handles truncated arrays)
    claims_raw = re.findall(r'"claim"\s*:\s*"([^"]+)"', raw)
    searches_raw = re.findall(r'"search"\s*:\s*"([^"]+)"', raw)
    if claims_raw:
        print(f"[fact_checker] used regex fallback, found {len(claims_raw)} claim(s)")
        result = []
        for i, claim in enumerate(claims_raw):
            search = searches_raw[i] if i < len(searches_raw) else claim[:40]
            result.append({"claim": claim, "search": search})
        return result

    print(f"[fact_checker] WARNING: claim parse failed. Raw:\n{raw[:300]}")
    return []


def _verify_claim(llm, claim: str, content: str) -> dict:
    messages = [
        SystemMessage(content=_VERIFY_SYSTEM),
        HumanMessage(content=_VERIFY_PROMPT.format(claim=claim, content=content[:3000])),
    ]
    resp = call_with_retry(llm, messages)
    raw = strip_json_fences(resp.content)
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, KeyError, TypeError):
        print(f"[fact_checker] WARNING: verify parse failed for {claim!r}. Raw:\n{raw[:200]}")
        return {"verified": False, "confidence": 0.0, "explanation": "parse error"}


# ---------------------------------------------------------------------------
# Node
# ---------------------------------------------------------------------------

def fact_checker(state: ChapterState) -> dict:
    chapter_id = state["chapter_id"]
    draft = state["draft"]

    print(f"[fact_checker] running for chapter: {chapter_id}")

    if not draft.strip():
        print(f"[fact_checker] draft is empty — skipping")
        return {"fact_annotations": []}

    llm = get_fast_llm()

    # Step 1: extract claims (uses its own higher-token LLM instance internally)
    claims = _extract_claims(draft)
    print(f"[fact_checker] extracted {len(claims)} claims")

    annotations = []
    for item in claims:
        claim = item["claim"]
        search = item["search"]
        # Step 2: retrieve reference content using the focused search term
        retrieved = retrieve_for_claim(claim, search_query=search)
        print(f"[fact_checker] claim: {claim!r:.70} → tier {retrieved['tier']} ({retrieved['source']}) [searched: {search!r}]")

        if not retrieved["content"]:
            # Tier 3: nothing found — auto-flag
            annotations.append({
                "claim": claim,
                "verified": False,
                "confidence": 0.0,
                "citation": "",
                "source": "none",
                "flagged": True,
                "explanation": "No reference material found",
            })
            continue

        # Step 3: LLM verification
        verdict = _verify_claim(llm, claim, retrieved["content"])
        confidence = float(verdict.get("confidence", 0.0))
        verified = bool(verdict.get("verified", False))
        flagged = (not verified) or (confidence < settings.fact_check_confidence_threshold)

        annotations.append({
            "claim": claim,
            "verified": verified,
            "confidence": confidence,
            "citation": retrieved["url"],
            "source": retrieved["source"],
            "flagged": flagged,
            "explanation": verdict.get("explanation", ""),
        })

    flagged_count = sum(1 for a in annotations if a["flagged"])
    print(f"[fact_checker] {flagged_count}/{len(annotations)} claims flagged")

    return {"fact_annotations": annotations}
