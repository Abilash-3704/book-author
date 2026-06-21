"""
Curriculum agent — plans the full textbook structure.

Runs exactly once per book. Its output is immutable; all downstream agents
treat it as ground truth (architecture doc §3.1).

Returns: BookState fields {curriculum, chapter_ids}
"""
import json
import re

from langchain_core.messages import HumanMessage, SystemMessage

from src.state import BookState
from src.utils.models import call_with_retry, get_strong_llm, strip_json_fences

_SYSTEM = (
    "You are a curriculum designer creating a university textbook outline. "
    "Return only a valid JSON object — no markdown fences, no prose, no comments."
)

_PROMPT = """\
Design a textbook curriculum with exactly {chapter_count} chapters.

Topic:    {topic}
Audience: {audience}
Depth:    {depth}

Return this JSON structure:
{{
  "chapters": [
    {{
      "id": "ch_001",
      "order_index": 0,
      "title": "Chapter title",
      "objectives": ["objective 1", "objective 2"],
      "concepts": ["concept1", "concept2"]
    }}
  ],
  "concept_graph": {{
    "concept_name": ["prerequisite_concept"]
  }},
  "style_spec": {{
    "reading_level": "undergraduate",
    "tone": "friendly and precise",
    "person": "second"
  }}
}}

Rules:
- Use IDs "ch_001", "ch_002", etc. in order
- order_index is 0-based
- Order chapters so prerequisites come first
- concept_graph keys are concepts; values are the concepts they depend on
- Absolutely no cycles in concept_graph
- 2-4 learning objectives per chapter
- 3-6 concepts per chapter
""".strip()


def _has_cycle(graph: dict) -> bool:
    """Return True if the concept dependency dict contains a cycle (DFS)."""
    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[str, int] = {}

    def dfs(node: str) -> bool:
        color[node] = GRAY
        for dep in graph.get(node, []):
            if color.get(dep) == GRAY:
                return True
            if color.get(dep, WHITE) == WHITE and dfs(dep):
                return True
        color[node] = BLACK
        return False

    for node in graph:
        if color.get(node, WHITE) == WHITE:
            if dfs(node):
                return True
    return False


def curriculum(state: BookState) -> dict:
    spec          = state["spec"]
    topic         = spec.get("topic",         "Unknown topic")
    audience      = spec.get("audience",      "general audience")
    depth         = spec.get("depth",         "conceptual")
    chapter_count = spec.get("chapter_count", 3)

    print(f"[curriculum] Planning {chapter_count} chapter(s) for: {topic}")

    llm  = get_strong_llm()
    resp = call_with_retry(llm, [
        SystemMessage(content=_SYSTEM),
        HumanMessage(content=_PROMPT.format(
            topic=topic, audience=audience,
            depth=depth, chapter_count=chapter_count,
        )),
    ])

    raw = strip_json_fences(resp.content)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        match = re.search(r'\{.*\}', raw, re.DOTALL)
        if not match:
            raise ValueError(f"Curriculum agent returned unparseable output:\n{raw[:300]}")
        data = json.loads(match.group())

    chapters      = data.get("chapters",      [])
    concept_graph = data.get("concept_graph", {})
    style_spec    = data.get("style_spec",    {})

    if len(chapters) != chapter_count:
        print(f"[curriculum] WARNING: requested {chapter_count} chapter(s), got {len(chapters)}")

    if _has_cycle(concept_graph):
        print("[curriculum] WARNING: cycle detected in concept_graph — clearing graph")
        concept_graph = {}

    # Inject shared context into every chapter spec
    for ch in chapters:
        ch.setdefault("id", f"ch_{ch.get('order_index', 0) + 1:03d}")
        ch["audience"] = audience
        ch["book_id"]  = state["book_id"]

    print(f"[curriculum] Chapter plan: {[ch['title'] for ch in chapters]}")

    return {
        "curriculum": {
            "chapters":      chapters,
            "concept_graph": concept_graph,
            "style_spec":    style_spec,
        },
        "chapter_ids": [ch["id"] for ch in chapters],
    }
