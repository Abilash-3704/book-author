"""
Database utilities — thread-safe for Phase 5 parallel execution.

LangGraph's Send API runs parallel chapter branches in ThreadPoolExecutor
threads. The old singleton event loop broke because _loop.run_until_complete()
raises RuntimeError when two threads call it concurrently (a loop can only
run in one thread at a time).

The fix: asyncio.run() creates a fresh event loop in the calling thread per
invocation. SQLite + aiosqlite works correctly with this pattern — each call
opens and closes its own connection to the database file.
"""
import asyncio
from contextlib import asynccontextmanager

from config import settings
from src.ledger.schema import make_engine, make_session_factory


@asynccontextmanager
async def get_session():
    """Async context manager that yields a DB session.

    Safe to call concurrently from multiple threads — each invocation creates
    its own engine and event loop, so there are no shared loop dependencies."""
    engine = make_engine(settings.ledger_db_path)
    sf = make_session_factory(engine)
    try:
        async with sf() as session:
            yield session
    finally:
        await engine.dispose()


def run_async(coro):
    """Run a coroutine synchronously.

    Creates a fresh event loop per call via asyncio.run(), making this safe
    to call from any thread including LangGraph's ThreadPoolExecutor workers."""
    return asyncio.run(coro)
