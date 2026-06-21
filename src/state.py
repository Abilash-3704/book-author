import operator
from typing import Annotated, TypedDict


class ChapterState(TypedDict):
    # Identity
    chapter_id: str
    book_id: str

    # Input
    spec: dict                       # title, objectives, concepts, audience

    # Working content
    draft: str                       # current prose

    # Verification outputs
    fact_annotations: list[dict]     # [{claim, verified, citation, flagged, confidence, source}]
    consistency_flags: list[dict]    # [{conflict_type, description, location, severity}]
    style_score: float
    style_issues: list[dict]

    # Loop guards
    fact_revision_count: int
    consistency_revision_count: int
    style_revision_count: int

    # Shared state snapshots (read-only inside nodes)
    ledger_snapshot: dict            # pulled fresh at writer node entry
    concept_graph: dict              # from curriculum agent, immutable

    # Terminal state
    approved: bool
    escalated: bool
    escalation_reason: str


class BookState(TypedDict):
    book_id: str
    spec: dict                                          # topic, audience, depth, chapter_count

    # Curriculum agent output (immutable after planning)
    curriculum: dict                                    # {chapters, concept_graph, style_spec}
    chapter_ids: list[str]                              # chapter IDs in curriculum order

    # Parallel chapter results — operator.add reducer appends each chapter's
    # [result_dict] list so concurrent run_chapter branches don't clobber each other
    approved_chapters: Annotated[list[dict], operator.add]

    output_path: str                                    # path to final Markdown file
