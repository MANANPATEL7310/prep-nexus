"""Workspace-isolated persistence for topics, source references, and normalization cache."""

from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.app.knowledge.coverage_analysis import CoverageEvaluation
from backend.app.knowledge.topic_mapping import TopicMappingResult
from backend.app.knowledge.topic_normalization import CachedDecision
from backend.app.models.topic import Topic, TopicNormalizationDecision, TopicSource


def load_normalization_decisions(
    db: Session,
    *,
    workspace_id: str,
) -> dict[tuple[str, str], CachedDecision]:
    rows = (
        db.execute(
            select(TopicNormalizationDecision).where(
                TopicNormalizationDecision.workspace_id == workspace_id
            )
        )
        .scalars()
        .all()
    )
    return {
        (row.key_a, row.key_b): CachedDecision(
            key_a=row.key_a,
            key_b=row.key_b,
            should_merge=row.should_merge,
            canonical_name=row.canonical_name,
            decision_source=row.decision_source,
            similarity_score=row.similarity_score,
            reason=row.reason,
        )
        for row in rows
    }


def save_normalization_decisions(
    db: Session,
    *,
    workspace_id: str,
    decisions: Sequence[CachedDecision],
) -> None:
    if not decisions:
        return
    existing = {
        (r.key_a, r.key_b): r
        for r in db.execute(
            select(TopicNormalizationDecision).where(
                TopicNormalizationDecision.workspace_id == workspace_id
            )
        )
        .scalars()
        .all()
    }
    for dec in decisions:
        pair = (dec.key_a, dec.key_b) if dec.key_a <= dec.key_b else (dec.key_b, dec.key_a)
        row = existing.get(pair)
        if row is None:
            row = TopicNormalizationDecision(
                workspace_id=workspace_id,
                key_a=pair[0],
                key_b=pair[1],
            )
            db.add(row)
        row.should_merge = dec.should_merge
        row.canonical_name = dec.canonical_name
        row.decision_source = dec.decision_source
        row.similarity_score = dec.similarity_score
        row.reason = dec.reason
    db.flush()


def replace_workspace_topics(
    db: Session,
    *,
    workspace_id: str,
    owner_id: str,
    mapped_with_coverage: Sequence[tuple[TopicMappingResult, CoverageEvaluation]],
) -> list[Topic]:
    """Idempotently replace a workspace's topics and sources (preserving topic IDs by key)."""
    existing_topics = {
        t.normalized_key: t
        for t in db.execute(select(Topic).where(Topic.workspace_id == workspace_id))
        .scalars()
        .all()
    }
    seen_keys: set[str] = set()
    saved_topics: list[Topic] = []

    for order_idx, (mapped, cov) in enumerate(mapped_with_coverage, start=1):
        grp = mapped.group
        seen_keys.add(grp.normalized_key)
        topic = existing_topics.get(grp.normalized_key)
        if topic is None:
            topic = Topic(
                workspace_id=workspace_id,
                owner_id=owner_id,
                normalized_key=grp.normalized_key,
                name=grp.canonical_name[:240],
            )
            db.add(topic)

        topic.name = grp.canonical_name[:240]
        topic.unit_name = grp.unit_name[:240] if grp.unit_name else None
        topic.unit_number = grp.unit_number
        topic.display_order = order_idx
        topic.from_syllabus = grp.from_syllabus
        topic.aliases_json = list(grp.aliases)
        topic.coverage_status = cov.status
        topic.meaningful_word_count = cov.meaningful_word_count
        topic.visual_count = cov.visual_count
        topic.table_count = cov.table_count
        topic.coverage_reason = cov.reason
        db.flush()

        # Replace topic sources cleanly
        db.execute(delete(TopicSource).where(TopicSource.topic_id == topic.id))
        for ref in mapped.sources:
            db.add(
                TopicSource(
                    topic_id=topic.id,
                    workspace_id=workspace_id,
                    document_id=ref.document_id,
                    chunk_id=ref.chunk_id,
                    ir_element_id=ref.ir_element_id,
                    page_number=ref.page_number,
                    source_type=ref.source_type,
                    asset_key=ref.asset_key,
                    relevance_score=ref.relevance_score,
                    match_reason=ref.match_reason,
                )
            )
        saved_topics.append(topic)

    for old_key, old_topic in existing_topics.items():
        if old_key not in seen_keys:
            db.delete(old_topic)

    db.flush()
    return saved_topics


def list_workspace_topics_with_sources(
    db: Session,
    *,
    workspace_id: str,
) -> tuple[list[Topic], dict[str, list[TopicSource]]]:
    topics = list(
        db.execute(
            select(Topic)
            .where(Topic.workspace_id == workspace_id)
            .order_by(
                Topic.unit_number.is_(None),
                Topic.unit_number.asc(),
                Topic.display_order.asc(),
                Topic.name.asc(),
            )
        )
        .scalars()
        .all()
    )
    if not topics:
        return [], {}
    sources = list(
        db.execute(select(TopicSource).where(TopicSource.workspace_id == workspace_id))
        .scalars()
        .all()
    )
    by_topic: dict[str, list[TopicSource]] = {}
    for src in sources:
        by_topic.setdefault(src.topic_id, []).append(src)
    return topics, by_topic
