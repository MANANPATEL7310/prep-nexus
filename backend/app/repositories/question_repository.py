"""Workspace-isolated persistence for past-paper questions and ranked important questions."""

from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.app.exam_analysis.priority_scoring import RankedQuestionDraft
from backend.app.exam_analysis.question_mapping import MappedPaperQuestion
from backend.app.models.question import ImportantQuestion, PaperQuestion


def replace_workspace_questions(
    db: Session,
    *,
    workspace_id: str,
    owner_id: str,
    mapped_paper_questions: Sequence[MappedPaperQuestion],
    ranked_historical: Sequence[RankedQuestionDraft],
    ranked_practice: Sequence[RankedQuestionDraft],
) -> tuple[list[PaperQuestion], list[ImportantQuestion]]:
    """Idempotently replace a workspace's extracted paper questions and ranked lists."""
    db.execute(delete(PaperQuestion).where(PaperQuestion.workspace_id == workspace_id))
    db.execute(delete(ImportantQuestion).where(ImportantQuestion.workspace_id == workspace_id))

    saved_paper: list[PaperQuestion] = []
    for mq in mapped_paper_questions:
        q = mq.question
        row = PaperQuestion(
            workspace_id=workspace_id,
            owner_id=owner_id,
            topic_id=mq.topic_id,
            paper_key=q.paper_key,
            paper_label=q.paper_label,
            exam_year=q.exam_year,
            exam_type=q.exam_type,
            question_number=q.question_number,
            subpart=q.subpart,
            question_text=q.question_text,
            normalized_text=q.normalized_text,
            marks=q.marks,
            page_start=q.page_start,
            page_end=q.page_end,
            source_document_ids_json=list(q.source_document_ids),
            match_confidence=mq.match_confidence,
            match_reason=mq.match_reason,
        )
        db.add(row)
        saved_paper.append(row)

    saved_important: list[ImportantQuestion] = []
    for rank_idx, draft in enumerate([*ranked_historical, *ranked_practice], start=1):
        row = ImportantQuestion(
            workspace_id=workspace_id,
            owner_id=owner_id,
            topic_id=draft.topic_id,
            rank=rank_idx,
            source_kind=draft.source_kind,
            priority_tier=draft.priority_tier,
            priority_score=draft.priority_score,
            question_text=draft.question_text,
            topic_name=draft.topic_name,
            distinct_paper_count=draft.distinct_paper_count,
            years_seen_json=list(draft.years_seen),
            avg_marks=draft.avg_marks,
            evidence_json=list(draft.evidence),
            reason=draft.reason,
        )
        db.add(row)
        saved_important.append(row)

    db.flush()
    return saved_paper, saved_important


def list_workspace_questions(
    db: Session,
    *,
    workspace_id: str,
) -> tuple[list[PaperQuestion], list[ImportantQuestion]]:
    paper_rows = list(
        db.execute(
            select(PaperQuestion)
            .where(PaperQuestion.workspace_id == workspace_id)
            .order_by(
                PaperQuestion.exam_year.is_(None),
                PaperQuestion.exam_year.desc(),
                PaperQuestion.paper_key.asc(),
                PaperQuestion.question_number.asc(),
            )
        )
        .scalars()
        .all()
    )
    imp_rows = list(
        db.execute(
            select(ImportantQuestion)
            .where(ImportantQuestion.workspace_id == workspace_id)
            .order_by(ImportantQuestion.rank.asc())
        )
        .scalars()
        .all()
    )
    return paper_rows, imp_rows
