import uuid
from sqlalchemy import (
    Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text,
    text,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from config import settings


class Base(DeclarativeBase):
    pass


class Chapter(Base):
    __tablename__ = "chapters"

    id = Column(String, primary_key=True)
    book_id = Column(String, nullable=False)
    title = Column(String, nullable=False)
    order_index = Column(Integer, nullable=False)
    status = Column(String, nullable=False, default="pending")  # pending|in_progress|approved|escalated
    revision_count = Column(Integer, default=0)
    approved_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=text("CURRENT_TIMESTAMP"))


class Term(Base):
    __tablename__ = "terms"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    chapter_id = Column(String, ForeignKey("chapters.id"))
    canonical_name = Column(String, nullable=False)
    definition = Column(Text, nullable=False)
    aliases = Column(Text, nullable=True)           # JSON array
    embedding_id = Column(String, nullable=True)    # reference into ChromaDB
    superseded = Column(Boolean, default=False)
    created_at = Column(DateTime, server_default=text("CURRENT_TIMESTAMP"))


class Symbol(Base):
    __tablename__ = "symbols"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    chapter_id = Column(String, ForeignKey("chapters.id"))
    symbol = Column(String, nullable=False)
    meaning = Column(Text, nullable=False)
    domain = Column(String, nullable=True)
    created_at = Column(DateTime, server_default=text("CURRENT_TIMESTAMP"))


class Claim(Base):
    __tablename__ = "claims"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    chapter_id = Column(String, ForeignKey("chapters.id"))
    statement = Column(Text, nullable=False)
    citation_url = Column(String, nullable=True)
    source = Column(String, nullable=True)          # local_corpus|wikipedia|web
    confidence = Column(Float, nullable=False)
    verified = Column(Boolean, nullable=False)
    created_at = Column(DateTime, server_default=text("CURRENT_TIMESTAMP"))


class Example(Base):
    __tablename__ = "examples"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    chapter_id = Column(String, ForeignKey("chapters.id"))
    description = Column(Text, nullable=False)
    concept_ids = Column(Text, nullable=True)       # JSON array
    example_type = Column(String, nullable=True)    # analogy|worked_problem|case_study
    created_at = Column(DateTime, server_default=text("CURRENT_TIMESTAMP"))


class ConceptNode(Base):
    __tablename__ = "concept_nodes"

    id = Column(String, primary_key=True)
    book_id = Column(String, nullable=False)
    name = Column(String, nullable=False)
    chapter_id = Column(String, nullable=True)
    bloom_level = Column(Integer, nullable=True)    # 1=remember … 6=create
    introduced_at_section = Column(String, nullable=True)


class ConceptEdge(Base):
    __tablename__ = "concept_edges"

    from_concept_id = Column(String, ForeignKey("concept_nodes.id"), primary_key=True)
    to_concept_id = Column(String, ForeignKey("concept_nodes.id"), primary_key=True)


class LedgerVersion(Base):
    __tablename__ = "ledger_versions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    chapter_id = Column(String, nullable=True)
    operation = Column(String, nullable=True)       # commit|supersede
    timestamp = Column(DateTime, server_default=text("CURRENT_TIMESTAMP"))


# ---------------------------------------------------------------------------
# Engine + session factory
# ---------------------------------------------------------------------------

def make_engine(db_path: str = settings.ledger_db_path):
    url = f"sqlite+aiosqlite:///{db_path}"
    return create_async_engine(url, echo=False)


def make_session_factory(engine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def init_db(engine) -> None:
    async with engine.begin() as conn:
        # WAL mode persists in the DB file — set once, survives new connections.
        # Allows concurrent readers + one writer without "database is locked" errors.
        await conn.execute(text("PRAGMA journal_mode=WAL"))
        await conn.run_sync(Base.metadata.create_all)
