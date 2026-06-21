"""
Assembler — stitches approved chapters into a single Markdown document.

Reads:
  - approved_chapters from BookState (prose + metadata, in parallel-delivered order)
  - terms table from ledger  → Glossary (alphabetical)
  - claims table from ledger → Bibliography (deduplicated by URL)

Writes: output/{book_id}.md
Returns: {"output_path": str}
"""
import os
import re

from sqlalchemy import select

_PREREQ_RE = re.compile(r'\[PREREQ:\s*([^\]]+)\]')

from src.db import get_session, run_async
from src.ledger.schema import Chapter, Claim, Term
from src.state import BookState


def _anchor(n: int, title: str) -> str:
    slug = re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')
    return f"chapter-{n}-{slug}"


async def _fetch_back_matter(book_id: str) -> tuple[list[dict], list[dict]]:
    """Read glossary terms and bibliography claims from the ledger."""
    async with get_session() as session:
        approved_ids = select(Chapter.id).where(
            Chapter.book_id == book_id,
            Chapter.status  == "approved",
        )

        terms_rows = await session.execute(
            select(Term)
            .where(Term.chapter_id.in_(approved_ids), Term.superseded == False)  # noqa: E712
            .order_by(Term.canonical_name)
        )
        terms = [
            {
                "name":       t.canonical_name,
                "definition": t.definition,
                "chapter_id": t.chapter_id,
            }
            for t in terms_rows.scalars().all()
        ]

        claims_rows = await session.execute(
            select(Claim).where(
                Claim.chapter_id.in_(approved_ids),
                Claim.verified      == True,   # noqa: E712
                Claim.citation_url  != None,
                Claim.citation_url  != "",
            )
        )
        bib = [
            {
                "statement": c.statement[:120],
                "url":       c.citation_url,
                "source":    c.source or c.citation_url,
            }
            for c in claims_rows.scalars().all()
        ]

    return terms, bib


def assembler(state: BookState) -> dict:
    book_id  = state["book_id"]
    spec     = state["spec"]
    approved = state["approved_chapters"]

    print(f"[assembler] received {len(approved)} chapter(s) — assembling document")

    # Parallel execution may deliver chapters out of curriculum order
    approved_sorted = sorted(approved, key=lambda c: c.get("order_index", 0))

    # chapter_id → human chapter number (for glossary back-references)
    ch_num = {c["chapter_id"]: i + 1 for i, c in enumerate(approved_sorted)}

    terms, bib = run_async(_fetch_back_matter(book_id))
    print(f"[assembler] glossary: {len(terms)} term(s), bibliography: {len(bib)} claim(s)")

    # -------------------------------------------------------------------
    # Build Markdown
    # -------------------------------------------------------------------
    lines: list[str] = []

    # Front matter
    topic = spec.get("topic", "Textbook")
    lines += [
        f"# {topic}",
        "",
        f"**Audience:** {spec.get('audience', '')}  ",
        f"**Depth:** {spec.get('depth', '')}",
        "",
        "---",
        "",
    ]

    # Table of contents
    lines += ["## Table of Contents", ""]
    for i, ch in enumerate(approved_sorted, 1):
        title  = ch.get("title", f"Chapter {i}")
        anchor = _anchor(i, title)
        note   = " *(escalated — awaiting human review)*" if ch.get("escalated") else ""
        lines.append(f"{i}. [{title}](#{anchor}){note}")
    lines += ["", "---", ""]

    # Chapter bodies
    for i, ch in enumerate(approved_sorted, 1):
        title     = ch.get("title", f"Chapter {i}")
        anchor    = _anchor(i, title)
        draft     = ch.get("draft", "").strip()
        escalated = ch.get("escalated", False)

        # Replace unresolved [PREREQ: concept] markers with the concept name
        # so escalated chapters still read naturally rather than showing debug artifacts.
        clean_draft = _PREREQ_RE.sub(lambda m: m.group(1), draft) if draft else ""

        lines += [f"## Chapter {i}: {title}", ""]
        if escalated:
            reason = ch.get("escalation_reason", "unspecified")
            lines += [
                f"> **Note:** This chapter was escalated for human review.",
                f"> Reason: {reason}",
                "",
            ]
        lines += [clean_draft if clean_draft else "*(draft not available)*", "", "---", ""]

    # Glossary
    if terms:
        lines += ["## Glossary", ""]
        for t in terms:
            num = ch_num.get(t["chapter_id"], "?")
            lines += [
                f"**{t['name']}** *(introduced in Chapter {num})*",
                "",
                t["definition"],
                "",
            ]
        lines += ["---", ""]

    # Bibliography
    if bib:
        lines += ["## Bibliography", ""]
        seen: set[str] = set()
        entry = 1
        for b in bib:
            url = b["url"]
            if url in seen:
                continue
            seen.add(url)
            lines.append(f"{entry}. [{b['source']}]({url})  ")
            lines.append(f"   *Claim:* {b['statement']}")
            lines.append("")
            entry += 1
        lines += ["---", ""]

    lines += ["*Generated by Multi-Agent Autonomous Textbook Author.*", ""]

    # Write file
    output_dir = "./output"
    os.makedirs(output_dir, exist_ok=True)
    output_path = os.path.join(output_dir, f"{book_id}.md")
    with open(output_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))

    print(f"[assembler] written → {output_path}")
    return {"output_path": output_path}
