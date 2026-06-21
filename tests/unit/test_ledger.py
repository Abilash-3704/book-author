"""
Ledger unit tests — run with: .venv/bin/python -m pytest tests/unit/test_ledger.py -v

All tests use an in-memory SQLite database so nothing is written to disk.
"""
import json
import pytest
import pytest_asyncio

from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

from src.ledger.schema import Base, Chapter, init_db
from src.ledger.queries import (
    commit_chapter,
    get_ledger_snapshot,
    insert_term,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def session_factory():
    """In-memory SQLite engine — created fresh per test function."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    await init_db(engine)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


@pytest_asyncio.fixture
async def seeded_session_factory(session_factory):
    """Session factory with two chapters pre-registered in the DB."""
    async with session_factory() as session:
        async with session.begin():
            session.add(Chapter(
                id="ch_001", book_id="book_test",
                title="Chapter 1", order_index=1, status="approved",
            ))
            session.add(Chapter(
                id="ch_002", book_id="book_test",
                title="Chapter 2", order_index=2, status="in_progress",
            ))
    return session_factory


# ---------------------------------------------------------------------------
# Test 1: insert a term and read it back
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_insert_and_read_term(seeded_session_factory):
    async with seeded_session_factory() as session:
        async with session.begin():
            await insert_term(
                session, "ch_001",
                name="gradient descent",
                definition="An iterative optimisation algorithm that minimises a loss function by stepping in the direction of steepest descent.",
            )

    # Read it back directly — we are testing insert_term, not the snapshot query.
    async with seeded_session_factory() as session:
        from sqlalchemy import select
        from src.ledger.schema import Term
        terms = (await session.execute(select(Term))).scalars().all()

    assert len(terms) == 1
    assert terms[0].canonical_name == "gradient descent"
    assert "optimisation" in terms[0].definition
    assert terms[0].superseded is False
    assert terms[0].chapter_id == "ch_001"


# ---------------------------------------------------------------------------
# Test 2: duplicate term raises ValueError
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_duplicate_term_raises(seeded_session_factory):
    async with seeded_session_factory() as session:
        async with session.begin():
            await insert_term(session, "ch_001", "kernel", "A function computing inner products in feature space.")

    with pytest.raises(ValueError, match="already exists"):
        async with seeded_session_factory() as session:
            async with session.begin():
                await insert_term(session, "ch_002", "kernel", "A different definition that conflicts.")


# ---------------------------------------------------------------------------
# Test 3: get_ledger_snapshot returns only terms from approved prior chapters
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_snapshot_isolation(seeded_session_factory):
    # Insert a term in ch_001 (approved) and one in ch_002 (in_progress)
    async with seeded_session_factory() as session:
        async with session.begin():
            await insert_term(session, "ch_001", "supervised learning",
                              "Learning from labelled training data.")

    # ch_002 is in_progress, so we need a separate term name to avoid duplicate error
    async with seeded_session_factory() as session:
        async with session.begin():
            await insert_term(session, "ch_002", "unsupervised learning",
                              "Learning from unlabelled data.")

    # Snapshot from ch_002's perspective: should see ch_001 terms only
    async with seeded_session_factory() as session:
        snapshot = await get_ledger_snapshot(session, chapter_id="ch_002")

    term_names = [t["name"] for t in snapshot["terms"]]
    assert "supervised learning" in term_names, "ch_001 approved term should be visible"
    assert "unsupervised learning" not in term_names, "ch_002 own (in-progress) term must not appear"


# ---------------------------------------------------------------------------
# Test 4: commit_chapter marks chapter approved and persists all entries
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_commit_chapter(session_factory):
    # Register a chapter
    async with session_factory() as session:
        async with session.begin():
            session.add(Chapter(
                id="ch_001", book_id="book_test",
                title="Intro to ML", order_index=1, status="in_progress",
            ))

    # Commit with terms, claims, examples
    async with session_factory() as session:
        async with session.begin():
            await commit_chapter(
                session,
                chapter_id="ch_001",
                terms=[{"name": "overfitting", "definition": "Model fits training data too closely."}],
                symbols=[{"symbol": "θ", "meaning": "Model parameters", "domain": "general"}],
                claims=[{
                    "statement": "Gradient descent was described by Cauchy in 1847.",
                    "citation_url": "https://example.com/cauchy",
                    "confidence": 0.95,
                    "verified": True,
                    "source": "wikipedia",
                }],
                examples=[{"description": "Ball-throwing as an analogy for projectile motion."}],
            )

    # Confirm chapter is approved and terms exist
    async with session_factory() as session:
        from sqlalchemy import select
        from src.ledger.schema import Chapter as Ch, Term, Claim, Example

        chapter = await session.get(Ch, "ch_001")
        assert chapter.status == "approved"

        terms = (await session.execute(select(Term))).scalars().all()
        assert len(terms) == 1
        assert terms[0].canonical_name == "overfitting"

        claims = (await session.execute(select(Claim))).scalars().all()
        assert len(claims) == 1
        assert claims[0].verified is True

        examples = (await session.execute(select(Example))).scalars().all()
        assert len(examples) == 1
        assert "Ball-throwing" in examples[0].description


# ---------------------------------------------------------------------------
# Helper: print the database contents (not a test — run manually)
# ---------------------------------------------------------------------------

async def print_db_state(session_factory):
    from sqlalchemy import select, text
    from src.ledger.schema import Term, Claim, Example, LedgerVersion

    async with session_factory() as session:
        tables = ["chapters", "terms", "symbols", "claims", "examples", "ledger_versions"]
        for table in tables:
            result = await session.execute(text(f"SELECT * FROM {table}"))
            rows = result.fetchall()
            print(f"\n{'='*50}")
            print(f"TABLE: {table} ({len(rows)} rows)")
            print(f"{'='*50}")
            for row in rows:
                print(dict(row._mapping))
