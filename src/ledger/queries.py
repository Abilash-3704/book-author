import json
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.ledger.schema import (
    Chapter, Claim, Example, LedgerVersion, Symbol, Term,
)


class LedgerVersionMismatch(Exception):
    """Raised by commit_chapter when the ledger was updated since the snapshot.

    The caller should re-fetch the snapshot, re-run detect_conflicts on the
    delta, and retry — or escalate if retries are exhausted."""
    def __init__(self, snapshot_version: int, current_version: int) -> None:
        self.snapshot_version = snapshot_version
        self.current_version  = current_version
        super().__init__(
            f"Ledger updated since snapshot "
            f"(snapshot={snapshot_version}, current={current_version})"
        )


# ---------------------------------------------------------------------------
# Terms
# ---------------------------------------------------------------------------

async def insert_term(
    session: AsyncSession,
    chapter_id: str,
    name: str,
    definition: str,
    aliases: list[str] | None = None,
) -> Term:
    """Insert a term. Raises ValueError if a non-superseded term with the
    same canonical_name already exists for this book (conflict must be
    resolved before committing)."""
    existing = await session.execute(
        select(Term).where(
            Term.canonical_name == name,
            Term.superseded == False,  # noqa: E712
        )
    )
    if existing.scalars().first():
        raise ValueError(f"Term '{name}' already exists in the ledger")

    term = Term(
        id=str(uuid.uuid4()),
        chapter_id=chapter_id,
        canonical_name=name,
        definition=definition,
        aliases=json.dumps(aliases or []),
    )
    session.add(term)
    return term


# ---------------------------------------------------------------------------
# Claims
# ---------------------------------------------------------------------------

async def insert_claim(
    session: AsyncSession,
    chapter_id: str,
    statement: str,
    citation_url: str | None,
    confidence: float,
    verified: bool = True,
    source: str | None = None,
) -> Claim:
    claim = Claim(
        id=str(uuid.uuid4()),
        chapter_id=chapter_id,
        statement=statement,
        citation_url=citation_url,
        confidence=confidence,
        verified=verified,
        source=source,
    )
    session.add(claim)
    return claim


# ---------------------------------------------------------------------------
# Examples
# ---------------------------------------------------------------------------

async def insert_example(
    session: AsyncSession,
    chapter_id: str,
    description: str,
    concept_ids: list[str] | None = None,
    example_type: str | None = None,
) -> Example:
    example = Example(
        id=str(uuid.uuid4()),
        chapter_id=chapter_id,
        description=description,
        concept_ids=json.dumps(concept_ids or []),
        example_type=example_type,
    )
    session.add(example)
    return example


# ---------------------------------------------------------------------------
# Symbols
# ---------------------------------------------------------------------------

async def insert_symbol(
    session: AsyncSession,
    chapter_id: str,
    symbol: str,
    meaning: str,
    domain: str | None = None,
) -> Symbol:
    sym = Symbol(
        id=str(uuid.uuid4()),
        chapter_id=chapter_id,
        symbol=symbol,
        meaning=meaning,
        domain=domain,
    )
    session.add(sym)
    return sym


# ---------------------------------------------------------------------------
# Ledger versioning (for optimistic locking)
# ---------------------------------------------------------------------------

async def get_ledger_version(session: AsyncSession) -> int:
    """Return the current ledger version (max id in ledger_versions, or 0)."""
    result = await session.execute(select(func.max(LedgerVersion.id)))
    return result.scalar() or 0


# ---------------------------------------------------------------------------
# Snapshot
# ---------------------------------------------------------------------------

async def get_ledger_snapshot(
    session: AsyncSession,
    chapter_id: str,
) -> dict[str, Any]:
    """Return all terms, symbols, and examples from approved chapters, plus
    the current ledger version for optimistic locking at commit time."""
    approved_chapters = select(Chapter.id).where(
        Chapter.status == "approved",
        Chapter.id != chapter_id,
    )

    terms_result = await session.execute(
        select(Term).where(
            Term.superseded == False,  # noqa: E712
            Term.chapter_id.in_(approved_chapters),
        )
    )
    terms = [
        {"id": t.id, "name": t.canonical_name, "definition": t.definition}
        for t in terms_result.scalars().all()
    ]

    symbols_result = await session.execute(
        select(Symbol).where(Symbol.chapter_id.in_(approved_chapters))
    )
    symbols = [
        {"id": s.id, "symbol": s.symbol, "meaning": s.meaning, "domain": s.domain}
        for s in symbols_result.scalars().all()
    ]

    examples_result = await session.execute(
        select(Example).where(Example.chapter_id.in_(approved_chapters))
    )
    examples = [
        {"id": e.id, "description": e.description}
        for e in examples_result.scalars().all()
    ]

    version = await get_ledger_version(session)

    return {"terms": terms, "symbols": symbols, "examples": examples, "version": version}


# ---------------------------------------------------------------------------
# Chapter registration
# ---------------------------------------------------------------------------

async def ensure_chapter(
    session: AsyncSession,
    chapter_id: str,
    book_id: str,
    title: str,
    order_index: int = 0,
) -> None:
    """Create the chapters row if it does not already exist.
    Safe to call multiple times — a no-op when the row is present."""
    existing = await session.get(Chapter, chapter_id)
    if existing is None:
        session.add(Chapter(
            id=chapter_id,
            book_id=book_id,
            title=title,
            order_index=order_index,
            status="in_progress",
        ))


# ---------------------------------------------------------------------------
# Atomic chapter commit
# ---------------------------------------------------------------------------

async def commit_chapter(
    session: AsyncSession,
    chapter_id: str,
    terms: list[dict],
    symbols: list[dict],
    claims: list[dict],
    examples: list[dict],
    snapshot_version: int | None = None,
) -> None:
    """Persist all ledger entries for a chapter atomically, then mark the
    chapter approved and bump ledger_versions. Callers must manage the
    session transaction (use async with session.begin()).

    If snapshot_version is provided and the ledger has been updated since the
    snapshot was taken, raises LedgerVersionMismatch so the caller can re-fetch
    the snapshot and retry (optimistic locking — architecture doc §4)."""

    # Optimistic locking check — must happen inside the same transaction
    if snapshot_version is not None:
        current = await get_ledger_version(session)
        if current > snapshot_version:
            raise LedgerVersionMismatch(snapshot_version, current)

    # Ensure the chapter row exists
    existing = await session.get(Chapter, chapter_id)
    if existing is None:
        raise ValueError(f"Chapter '{chapter_id}' not found — register it before committing")

    for t in terms:
        await insert_term(session, chapter_id, t["name"], t["definition"], t.get("aliases"))

    for s in symbols:
        await insert_symbol(session, chapter_id, s["symbol"], s["meaning"], s.get("domain"))

    for c in claims:
        await insert_claim(
            session, chapter_id, c["statement"],
            c.get("citation_url"), c["confidence"],
            c.get("verified", True), c.get("source"),
        )

    for e in examples:
        await insert_example(session, chapter_id, e["description"], e.get("concept_ids"), e.get("example_type"))

    # Mark chapter approved
    existing.status = "approved"

    # Bump ledger version
    session.add(LedgerVersion(chapter_id=chapter_id, operation="commit"))
