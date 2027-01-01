"""Phase 9 exam analysis pipeline: past-paper stitching, topic mapping, scoring, and practice items."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.exam_analysis.important_questions import build_practice_questions
from backend.app.exam_analysis.paper_parser import group_past_papers, parse_all_past_papers
from backend.app.exam_analysis.priority_scoring import score_historical_questions
from backend.app.exam_analysis.question_mapping import map_questions_to_topics
from backend.app.models.chunk import DocumentChunk
from backend.app.models.document import Document
from backend.app.models.element import DocumentElement as ORMElement
from backend.app.models.question import ImportantQuestion, PaperQuestion
from backend.app.models.topic import Topic, TopicSource
from backend.app.providers.ai_gateway import AIGateway
from backend.app.repositories import question_repository as q_repo
from backend.app.schemas.question import (
    ImportantQuestionOut,
    PaperQuestionOut,
    QuestionListResponse,
)


def _to_important_out(row: ImportantQuestion) -> ImportantQuestionOut:
    tier = row.priority_tier if row.priority_tier in ("high", "medium", "low") else "medium"
    kind = row.source_kind if row.source_kind in ("historical", "practice_generated") else "practice_generated"
    return ImportantQuestionOut(
        id=row.id,
        rank=row.rank,
        source_kind=kind,  # type: ignore[arg-type]
        priority_tier=tier,  # type: ignore[arg-type]
        priority_score=row.priority_score,
        question_text=row.question_text,
        topic_id=row.topic_id,
        topic_name=row.topic_name,
        distinct_paper_count=row.distinct_paper_count,
        years_seen=list(row.years_seen_json or []),
        avg_marks=row.avg_marks,
        evidence=list(row.evidence_json or []),
        reason=row.reason,
    )


def _to_paper_out(row: PaperQuestion) -> PaperQuestionOut:
    return PaperQuestionOut(
        id=row.id,
        paper_key=row.paper_key,
        paper_label=row.paper_label,
        exam_year=row.exam_year,
        exam_type=row.exam_type,
        question_number=row.question_number,
        subpart=row.subpart,
        question_text=row.question_text,
        marks=row.marks,
        page_start=row.page_start,
        page_end=row.page_end,
        source_document_ids=list(row.source_document_ids_json or []),
        topic_id=row.topic_id,
        match_confidence=row.match_confidence,
        match_reason=row.match_reason,
    )


def get_workspace_questions_response(
    db: Session,
    *,
    workspace_id: str,
) -> QuestionListResponse:
    docs = list(
        db.execute(
            select(Document).where(
                Document.workspace_id == workspace_id,
                Document.status != "deleted",
            )
        )
        .scalars()
        .all()
    )
    distinct_groups = group_past_papers(docs)
    paper_rows, imp_rows = q_repo.list_workspace_questions(db, workspace_id=workspace_id)

    historical = [_to_important_out(r) for r in imp_rows if r.source_kind == "historical"]
    practice = [_to_important_out(r) for r in imp_rows if r.source_kind == "practice_generated"]

    return QuestionListResponse(
        workspace_id=workspace_id,
        has_past_papers=bool(distinct_groups),
        distinct_paper_count=len(distinct_groups),
        historical_questions=historical,
        practice_questions=practice,
        extracted_paper_questions=[_to_paper_out(r) for r in paper_rows],
    )


def _load_topic_excerpts(db: Session, *, workspace_id: str) -> dict[str, str]:
    sources = list(
        db.execute(
            select(TopicSource).where(
                TopicSource.workspace_id == workspace_id,
                TopicSource.chunk_id.is_not(None),
            )
        )
        .scalars()
        .all()
    )
    chunk_ids = list({s.chunk_id for s in sources if s.chunk_id})
    if not chunk_ids:
        return {}
    chunks = {
        c.id: c.content
        for c in db.execute(select(DocumentChunk).where(DocumentChunk.id.in_(chunk_ids)))
        .scalars()
        .all()
    }
    excerpts: dict[str, list[str]] = {}
    for s in sources:
        if s.chunk_id and s.chunk_id in chunks:
            excerpts.setdefault(s.topic_id, []).append(chunks[s.chunk_id])
    return {tid: "\n\n".join(parts)[:1500] for tid, parts in excerpts.items()}


def run_exam_analysis(
    db: Session,
    *,
    workspace_id: str,
    owner_id: str,
    use_llm: bool = False,
    max_practice_questions: int = 10,
    ai_gateway: AIGateway | None = None,
    current_year: int | None = None,
) -> QuestionListResponse:
    """Analyze optional past papers and rank historical + labeled practice questions."""
    docs = list(
        db.execute(
            select(Document).where(
                Document.workspace_id == workspace_id,
                Document.status == "uploaded",
            )
        )
        .scalars()
        .all()
    )
    paper_doc_ids = [d.id for d in docs if d.role == "past_paper"]
    elements_by_doc: dict[str, list[ORMElement]] = {}
    if paper_doc_ids:
        els = list(
            db.execute(
                select(ORMElement)
                .where(
                    ORMElement.workspace_id == workspace_id,
                    ORMElement.document_id.in_(paper_doc_ids),
                )
                .order_by(ORMElement.document_id.asc(), ORMElement.reading_order.asc())
            )
            .scalars()
            .all()
        )
        for el in els:
            elements_by_doc.setdefault(el.document_id, []).append(el)

    topics = list(
        db.execute(select(Topic).where(Topic.workspace_id == workspace_id))
        .scalars()
        .all()
    )
    topics_by_id = {t.id: t for t in topics}

    parsed_questions, _distinct_count = parse_all_past_papers(docs, elements_by_doc)
    mapped_questions = map_questions_to_topics(parsed_questions, topics)
    ranked_historical = score_historical_questions(
        mapped_questions,
        topics_by_id,
        current_year=current_year,
    )

    excerpts = _load_topic_excerpts(db, workspace_id=workspace_id) if use_llm else {}
    gateway = ai_gateway
    if use_llm and gateway is None:
        gateway = AIGateway()

    ranked_practice = build_practice_questions(
        topics,
        historical_drafts=ranked_historical,
        topic_excerpts=excerpts,
        max_practice_questions=max_practice_questions,
        use_llm=use_llm,
        ai_gateway=gateway,
        db=db,
        owner_id=owner_id,
        workspace_id=workspace_id,
    )

    q_repo.replace_workspace_questions(
        db,
        workspace_id=workspace_id,
        owner_id=owner_id,
        mapped_paper_questions=mapped_questions,
        ranked_historical=ranked_historical,
        ranked_practice=ranked_practice,
    )
    db.commit()
    return get_workspace_questions_response(db, workspace_id=workspace_id)
