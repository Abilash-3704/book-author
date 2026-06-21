"""
Style node — heuristic-only, no LLM calls.

Checks:
  1. Average sentence length (proxy for reading level)
  2. Passive voice density  (was/were/been + past-participle pattern)
  3. Second-person consistency  (mixing "you" and "one")

Scoring (each component contributes equally, weight 1/3):
  sentence_length  : ideal avg 15–22 words  → 1.0; outside range → decays linearly
  passive_voice    : ≤15% passive → 1.0; scales to 0.0 at 50%
  person_consistency: consistent → 1.0; mixed → 0.5

style_score = weighted average of the three components.

Style NEVER hard-blocks approval — if the budget is exhausted the chapter
is approved with warnings rather than escalated (architecture doc §13.5).
"""
import re

from config import settings
from src.state import ChapterState

# Regex for passive-voice candidates: a form of "be" followed by a past-participle
# (words ending in -ed, -en, -ne, -wn, -t that look like past participles)
_BE_FORMS = re.compile(
    r'\b(?:was|were|is|are|been|be|being)\s+\w+(?:ed|en|ne|wn|nt)\b',
    re.IGNORECASE,
)

_SENTENCE_SPLIT = re.compile(r'(?<=[.!?])\s+')


def _analyse_sentences(text: str) -> dict:
    sentences = [s.strip() for s in _SENTENCE_SPLIT.split(text) if s.strip()]
    if not sentences:
        return {"count": 0, "avg_words": 0, "score": 1.0}

    word_counts = [len(s.split()) for s in sentences]
    avg = sum(word_counts) / len(word_counts)

    # Ideal range: 15–22 words. Score decays outside that range.
    if 15 <= avg <= 22:
        score = 1.0
    elif avg < 15:
        score = max(0.0, avg / 15)
    else:  # avg > 22
        score = max(0.0, 1.0 - (avg - 22) / 20)

    return {"count": len(sentences), "avg_words": round(avg, 1), "score": round(score, 3)}


def _analyse_passive(text: str) -> dict:
    sentences = _SENTENCE_SPLIT.split(text)
    if not sentences:
        return {"passive_count": 0, "density": 0.0, "score": 1.0}

    passive_sentences = sum(1 for s in sentences if _BE_FORMS.search(s))
    density = passive_sentences / len(sentences)

    # ≤15% → 1.0, scales to 0.0 at 50%
    if density <= 0.15:
        score = 1.0
    else:
        score = max(0.0, 1.0 - (density - 0.15) / 0.35)

    return {
        "passive_count": passive_sentences,
        "density": round(density, 3),
        "score": round(score, 3),
    }


def _analyse_person(text: str) -> dict:
    lower = text.lower()
    has_you  = bool(re.search(r'\byou\b|\byour\b', lower))
    has_one  = bool(re.search(r'\bone\b|\bone\'s\b', lower))
    mixed    = has_you and has_one
    score    = 0.5 if mixed else 1.0
    return {"has_you": has_you, "has_one": has_one, "mixed": mixed, "score": score}


def style(state: ChapterState) -> dict:
    chapter_id = state["chapter_id"]
    draft      = state["draft"]

    print(f"[style] running for chapter: {chapter_id}")

    if not draft.strip():
        print(f"[style] draft is empty — approving with no style checks")
        return {"style_score": 1.0, "style_issues": [], "approved": True}

    sent  = _analyse_sentences(draft)
    pasv  = _analyse_passive(draft)
    pers  = _analyse_person(draft)

    style_score = round((sent["score"] + pasv["score"] + pers["score"]) / 3, 3)

    issues: list[dict] = []
    if sent["score"] < 0.8:
        issues.append({
            "type": "sentence_length",
            "detail": f"Average sentence length is {sent['avg_words']} words "
                      f"(ideal 15–22). Score: {sent['score']}",
        })
    if pasv["score"] < 0.8:
        issues.append({
            "type": "passive_voice",
            "detail": f"{pasv['passive_count']} of {sent['count']} sentences use passive voice "
                      f"({pasv['density']*100:.0f}%). Score: {pasv['score']}",
        })
    if pers["mixed"]:
        issues.append({
            "type": "person_consistency",
            "detail": "Draft mixes second-person 'you' and impersonal 'one'. Pick one and be consistent.",
        })

    print(
        f"[style] score={style_score} "
        f"(sentences={sent['score']}, passive={pasv['score']}, person={pers['score']})"
    )

    rev_count = state.get("style_revision_count", 0)
    threshold = settings.min_style_score

    if style_score >= threshold:
        print(f"[style] score {style_score} >= {threshold} → approved")
        return {"style_score": style_score, "style_issues": issues, "approved": True}

    # Score below threshold
    if rev_count >= settings.max_style_revisions:
        # Style never hard-blocks: approve with warnings attached
        print(f"[style] revision budget exhausted — approving with style warnings")
        return {
            "style_score": style_score,
            "style_issues": issues,
            "approved": True,
        }

    print(f"[style] score {style_score} < {threshold} — requesting revision {rev_count + 1}")
    return {"style_score": style_score, "style_issues": issues}
    # Note: approved is NOT set here — the router will send back to writer.
