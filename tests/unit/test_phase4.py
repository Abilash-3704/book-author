"""
Phase 4 unit tests.

Tests the conflict-detection logic and the atomic commit without making
LLM calls — the pure detect_conflicts() function is tested directly,
and the DB commit is tested against an in-memory SQLite database.

Run with:  .venv/bin/python -m pytest tests/unit/test_phase4.py -v
"""
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy import text

from src.ledger.schema import Base, Chapter, init_db
from src.ledger.queries import commit_chapter, ensure_chapter, get_ledger_snapshot
from src.nodes.consistency import detect_conflicts


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def sf():
    """Fresh in-memory SQLite session factory per test."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    await init_db(engine)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


# ---------------------------------------------------------------------------
# Test 1: detect_conflicts — term_redefinition
# ---------------------------------------------------------------------------

def test_term_redefinition_flagged():
    snapshot = {
        "terms":   [{"id": "t1", "name": "gradient descent", "definition": "An iterative optimiser."}],
        "symbols": [],
        "examples": [],
    }
    # Chapter 2 tries to define the same term
    defined = [{"name": "gradient descent", "definition": "A method that follows the negative gradient."}]
    flags = detect_conflicts(defined, [], [], [], snapshot)

    assert len(flags) == 1
    assert flags[0]["conflict_type"] == "term_redefinition"
    assert flags[0]["severity"]      == "critical"
    assert "gradient descent" in flags[0]["description"]


# ---------------------------------------------------------------------------
# Test 2: detect_conflicts — symbol_reuse with different meaning
# ---------------------------------------------------------------------------

def test_symbol_reuse_different_meaning():
    snapshot = {
        "terms":   [],
        "symbols": [{"id": "s1", "symbol": "α", "meaning": "learning rate"}],
        "examples": [],
    }
    symbols = [{"symbol": "α", "meaning": "significance level"}]
    flags = detect_conflicts([], [], symbols, [], snapshot)

    assert len(flags) == 1
    assert flags[0]["conflict_type"] == "symbol_reuse"
    assert flags[0]["severity"]      == "critical"


# ---------------------------------------------------------------------------
# Test 3: detect_conflicts — same symbol, same meaning → no flag
# ---------------------------------------------------------------------------

def test_symbol_same_meaning_no_flag():
    snapshot = {
        "terms":   [],
        "symbols": [{"id": "s1", "symbol": "θ", "meaning": "model parameters"}],
        "examples": [],
    }
    symbols = [{"symbol": "θ", "meaning": "model parameters"}]
    flags = detect_conflicts([], [], symbols, [], snapshot)
    assert flags == []


# ---------------------------------------------------------------------------
# Test 4: detect_conflicts — prereq_missing
# ---------------------------------------------------------------------------

def test_prereq_missing_flagged():
    snapshot = {"terms": [], "symbols": [], "examples": []}
    # Chapter uses "backpropagation" but it's not defined anywhere
    flags = detect_conflicts([], ["backpropagation"], [], [], snapshot)

    assert len(flags) == 1
    assert flags[0]["conflict_type"] == "prereq_missing"
    assert flags[0]["severity"]      == "critical"


# ---------------------------------------------------------------------------
# Test 5: detect_conflicts — term used that IS in ledger → no prereq flag
# ---------------------------------------------------------------------------

def test_used_term_in_ledger_no_flag():
    snapshot = {
        "terms":   [{"id": "t1", "name": "overfitting", "definition": "When model fits training data too closely."}],
        "symbols": [],
        "examples": [],
    }
    flags = detect_conflicts([], ["overfitting"], [], [], snapshot)
    assert flags == []


# ---------------------------------------------------------------------------
# Test 6: example_repeat → warning (not critical)
# ---------------------------------------------------------------------------

def test_example_repeat_is_warning():
    snapshot = {
        "terms": [],
        "symbols": [],
        "examples": [{"description": "spam filter as a classification example"}],
    }
    # High word overlap: spam, filter, classification, example all repeat
    examples = ["spam filter example demonstrating classification"]
    flags = detect_conflicts([], [], [], examples, snapshot)

    assert any(f["conflict_type"] == "example_repeat" for f in flags)
    assert all(f["severity"] == "warning" for f in flags if f["conflict_type"] == "example_repeat")


# ---------------------------------------------------------------------------
# Test 7: two chapters — second gets term_redefinition via full DB flow
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_two_chapters_same_term_conflict(sf):
    """Chapter 1 commits 'neural network'. Chapter 2's snapshot sees it and
    detect_conflicts should flag a redefinition."""

    # Register and commit Chapter 1
    async with sf() as session:
        async with session.begin():
            await ensure_chapter(session, "ch_001", "book_test", "Introduction to Neural Networks")

    async with sf() as session:
        async with session.begin():
            await commit_chapter(
                session, "ch_001",
                terms=[{"name": "neural network",
                         "definition": "A computational model inspired by biological neurons."}],
                symbols=[],
                claims=[],
                examples=[{"description": "A simple perceptron classifying hand-written digits."}],
            )

    # Register Chapter 2 (in_progress)
    async with sf() as session:
        async with session.begin():
            await ensure_chapter(session, "ch_002", "book_test", "Deep Learning")

    # Chapter 2 gets its ledger snapshot — should see ch_001's terms
    async with sf() as session:
        snapshot = await get_ledger_snapshot(session, "ch_002")

    assert len(snapshot["terms"]) == 1
    assert snapshot["terms"][0]["name"] == "neural network"

    # Simulate Chapter 2's draft defining "neural network" again
    ch2_defined = [{"name": "neural network",
                     "definition": "Layered computational units that learn from data."}]
    flags = detect_conflicts(ch2_defined, [], [], [], snapshot)

    # Must have exactly one critical term_redefinition flag
    critical = [f for f in flags if f["severity"] == "critical"]
    assert len(critical) == 1
    assert critical[0]["conflict_type"] == "term_redefinition"
    print(f"\n  Conflict detected: {critical[0]['description']}")


# ---------------------------------------------------------------------------
# Test 8: successful commit → ledger_versions row is written
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_commit_writes_ledger_version(sf):
    async with sf() as session:
        async with session.begin():
            await ensure_chapter(session, "ch_001", "book_test", "Linear Algebra Basics")

    async with sf() as session:
        async with session.begin():
            await commit_chapter(
                session, "ch_001",
                terms=[{"name": "eigenvalue", "definition": "A scalar λ such that Av = λv."}],
                symbols=[{"symbol": "λ", "meaning": "eigenvalue"}],
                claims=[{"statement": "Eigenvalues were studied by Euler.", "citation_url": "",
                          "confidence": 0.9, "verified": True, "source": "wikipedia"}],
                examples=[],
            )

    # Print and assert ledger_versions
    async with sf() as session:
        rows = (await session.execute(text("SELECT * FROM ledger_versions"))).fetchall()
        print(f"\n  ledger_versions rows: {[dict(r._mapping) for r in rows]}")

    assert len(rows) == 1
    assert rows[0]._mapping["chapter_id"] == "ch_001"
    assert rows[0]._mapping["operation"]  == "commit"
