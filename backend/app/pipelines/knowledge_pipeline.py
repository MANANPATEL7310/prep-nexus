"""Workspace knowledge pipeline: Phase 7 indexing + Phase 8 topics, mapping, and coverage."""

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.knowledge.coverage_analysis import evaluate_topic_coverage
from backend.app.knowledge.topic_extraction import CandidateTopic, extract_candidate_topics
from backend.app.knowledge.topic_mapping import map_topics_to_sources
from backend.app.knowledge.topic_normalization import (
    normalize_topic_key,
    normalize_topics,
)
from backend.app.models.chunk import DocumentChunk
from backend.app.models.document import Document
from backend.app.models.element import DocumentElement as ORMElement
from backend.app.providers.ai_gateway import AIGateway
from backend.app.repositories import topic_repository as topic_repo
from backend.app.retrieval.indexing import index_document_chunks
from backend.app.schemas.topic import (
    CoverageSummaryOut,
    KnowledgeBuildResponse,
    TopicListResponse,
    TopicOut,
    TopicSourceOut,
    UnitGroupOut,
)


def _mean_vector(vectors: Sequence[Sequence[float]]) -> list[float] | None:
    if not vectors:
        return None
    dims = len(vectors[0])
    if dims == 0:
        return None
    acc = [0.0] * dims
    for v in vectors:
        if len(v) != dims:
            continue
        for i, x in enumerate(v):
            acc[i] += float(x)
    count = float(len(vectors))
    return [x / count for x in acc]


def _derive_topic_embeddings_from_chunks(
    candidates: Sequence[CandidateTopic],
    chunks: Sequence[DocumentChunk],
) -> dict[str, list[float]]:
    """Reuse existing 512-dim chunk embeddings for topic similarity with ZERO extra model calls."""
    by_doc_heading: dict[str, list[list[float]]] = {}
    for ch in chunks:
        if not ch.embedding:
            continue
        hp = (ch.heading_path or "").strip()
        if hp:
            leaf = hp.split(" > ")[-1].strip()
            key = normalize_topic_key(leaf)
            by_doc_heading.setdefault(key, []).append(list(ch.embedding))
            full_key = normalize_topic_key(hp)
            if full_key != key:
                by_doc_heading.setdefault(full_key, []).append(list(ch.embedding))

    out: dict[str, list[float]] = {}
    for cand in candidates:
        key = normalize_topic_key(cand.name)
        if key in out:
            continue
        vecs = by_doc_heading.get(key)
        if vecs:
            pooled = _mean_vector(vecs)
            if pooled is not None:
                out[key] = pooled
    return out


def get_workspace_topic_tree(
    db: Session,
    *,
    workspace_id: str,
    min_covered_words: int | None = None,
) -> TopicListResponse:
    settings = get_settings()
    threshold = settings.coverage_min_words if min_covered_words is None else min_covered_words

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
    filenames = {d.id: d.filename for d in docs}
    has_syllabus = any(d.role == "syllabus" for d in docs)

    topics, sources_by_topic = topic_repo.list_workspace_topics_with_sources(
        db, workspace_id=workspace_id
    )

    unit_buckets: dict[tuple[int | None, str], list[TopicOut]] = {}
    summary = {"COVERED": 0, "THIN": 0, "VISUAL_ONLY": 0, "MISSING": 0}

    for t in topics:
        status_key = t.coverage_status if t.coverage_status in summary else "MISSING"
        summary[status_key] += 1
        src_outs = [
            TopicSourceOut(
                id=s.id,
                document_id=s.document_id,
                filename=filenames.get(s.document_id),
                chunk_id=s.chunk_id,
                ir_element_id=s.ir_element_id,
                page_number=s.page_number,
                source_type=s.source_type,
                asset_key=s.asset_key,
                relevance_score=s.relevance_score,
                match_reason=s.match_reason,
            )
            for s in sources_by_topic.get(t.id, [])
        ]
        t_out = TopicOut(
            id=t.id,
            workspace_id=t.workspace_id,
            name=t.name,
            unit_name=t.unit_name,
            unit_number=t.unit_number,
            display_order=t.display_order,
            from_syllabus=t.from_syllabus,
            aliases=list(t.aliases_json or []),
            coverage_status=status_key,  # type: ignore[arg-type]
            meaningful_word_count=t.meaningful_word_count,
            visual_count=t.visual_count,
            table_count=t.table_count,
            coverage_reason=t.coverage_reason,
            sources=src_outs,
        )
        u_label = t.unit_name or (f"Unit {t.unit_number}" if t.unit_number is not None else "General")
        bucket_key = (t.unit_number, u_label)
        unit_buckets.setdefault(bucket_key, []).append(t_out)

    ordered_keys = sorted(
        unit_buckets.keys(),
        key=lambda k: (k[0] is None, k[0] if k[0] is not None else 9999, k[1].lower()),
    )
    units = [
        UnitGroupOut(unit_number=k[0], unit_name=k[1], topics=unit_buckets[k])
        for k in ordered_keys
    ]

    return TopicListResponse(
        workspace_id=workspace_id,
        has_syllabus=has_syllabus,
        coverage_summary=CoverageSummaryOut(
            total_topics=len(topics),
            covered=summary["COVERED"],
            thin=summary["THIN"],
            visual_only=summary["VISUAL_ONLY"],
            missing=summary["MISSING"],
            min_covered_words=threshold,
        ),
        units=units,
    )


def build_workspace_knowledge(
    db: Session,
    *,
    workspace_id: str,
    owner_id: str,
    ai_gateway: AIGateway | None = None,
    use_llm: bool | None = None,
    min_covered_words: int | None = None,
    run_indexing: bool = True,
) -> KnowledgeBuildResponse:
    """Index documents (optional), organize canonical topics, map sources, and score coverage."""
    settings = get_settings()
    effective_use_llm = settings.topic_norm_use_llm if use_llm is None else use_llm
    threshold = settings.coverage_min_words if min_covered_words is None else min_covered_words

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

    indexed_docs = 0
    embedded_chunks = 0
    reused_chunks = 0

    gateway = ai_gateway
    if run_indexing and docs:
        gw_for_index = gateway or AIGateway()
        for doc in docs:
            if doc.role == "past_paper":
                continue
            s = index_document_chunks(
                db,
                document_id=doc.id,
                workspace_id=workspace_id,
                ai_gateway=gw_for_index,
            )
            indexed_docs += 1
            embedded_chunks += s.embedded_chunks
            reused_chunks += s.reused_chunks

    all_elements = list(
        db.execute(
            select(ORMElement)
            .where(ORMElement.workspace_id == workspace_id)
            .order_by(ORMElement.document_id.asc(), ORMElement.reading_order.asc())
        )
        .scalars()
        .all()
    )
    elements_by_doc: dict[str, list[ORMElement]] = {}
    for el in all_elements:
        elements_by_doc.setdefault(el.document_id, []).append(el)

    all_chunks = list(
        db.execute(select(DocumentChunk).where(DocumentChunk.workspace_id == workspace_id))
        .scalars()
        .all()
    )
    faculty_doc_ids = {d.id for d in docs if d.role == "faculty_material"}
    faculty_elements = [el for el in all_elements if el.document_id in faculty_doc_ids]
    faculty_chunks = [ch for ch in all_chunks if ch.document_id in faculty_doc_ids]

    candidates, _has_syllabus = extract_candidate_topics(docs, elements_by_doc)
    topic_embeddings = _derive_topic_embeddings_from_chunks(candidates, all_chunks)
    cached = topic_repo.load_normalization_decisions(db, workspace_id=workspace_id)

    gw_for_norm = gateway
    if effective_use_llm and gw_for_norm is None:
        gw_for_norm = AIGateway()

    groups, norm_stats = normalize_topics(
        candidates,
        topic_embeddings=topic_embeddings,
        cached_decisions=cached,
        use_llm=effective_use_llm,
        ai_gateway=gw_for_norm,
        db=db,
        owner_id=owner_id,
        workspace_id=workspace_id,
    )
    topic_repo.save_normalization_decisions(
        db,
        workspace_id=workspace_id,
        decisions=norm_stats.new_decisions,
    )

    mapped = map_topics_to_sources(
        groups,
        faculty_elements=faculty_elements,
        faculty_chunks=faculty_chunks,
    )
    mapped_with_cov = [
        (m, evaluate_topic_coverage(m.matched_elements, min_covered_words=threshold))
        for m in mapped
    ]
    topic_repo.replace_workspace_topics(
        db,
        workspace_id=workspace_id,
        owner_id=owner_id,
        mapped_with_coverage=mapped_with_cov,
    )
    db.commit()

    tree = get_workspace_topic_tree(
        db,
        workspace_id=workspace_id,
        min_covered_words=threshold,
    )
    return KnowledgeBuildResponse(
        **tree.model_dump(),
        indexed_documents=indexed_docs,
        embedded_chunks=embedded_chunks,
        reused_chunks=reused_chunks,
        llm_pairs_checked=norm_stats.llm_pairs_checked,
        cached_pairs_reused=norm_stats.cached_pairs_reused,
    )
