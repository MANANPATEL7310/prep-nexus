"""Workspace-isolated pgvector + keyword chunk repository with SQLite offline fallback."""

import math
import re
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.models.chunk import DocumentChunk
from backend.app.models.document import Document
from backend.app.retrieval.chunking import ChunkDraft

_TOKEN_RE = re.compile(r"[a-zA-Z0-9]+(?:[-_+#][a-zA-Z0-9]+)*")


def _cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def _tokenize_for_keyword(text: str) -> list[str]:
    return [tok.lower() for tok in _TOKEN_RE.findall(text) if len(tok) >= 2]


def _is_postgres(db: Session) -> bool:
    bind = db.get_bind()
    return bind is not None and bind.dialect.name == "postgresql"


def list_document_chunks(
    db: Session,
    *,
    document_id: str,
    workspace_id: str | None = None,
) -> list[DocumentChunk]:
    stmt = select(DocumentChunk).where(DocumentChunk.document_id == document_id)
    if workspace_id is not None:
        stmt = stmt.where(DocumentChunk.workspace_id == workspace_id)
    stmt = stmt.order_by(DocumentChunk.chunk_index.asc())
    return list(db.execute(stmt).scalars().all())


def upsert_document_chunks(
    db: Session,
    *,
    workspace_id: str,
    document_id: str,
    owner_id: str,
    drafts_and_vectors: Sequence[tuple[ChunkDraft, list[float]]],
    embedding_model: str = "Qwen/Qwen3-Embedding-0.6B",
) -> int:
    """Idempotently save chunks for a document keyed by (document_id, chunk_index)."""
    existing = list_document_chunks(db, document_id=document_id, workspace_id=workspace_id)
    existing_by_idx = {c.chunk_index: c for c in existing}
    seen_indices: set[int] = set()

    for draft, vector in drafts_and_vectors:
        seen_indices.add(draft.chunk_index)
        row = existing_by_idx.get(draft.chunk_index)
        if row is None:
            row = DocumentChunk(
                workspace_id=workspace_id,
                document_id=document_id,
                owner_id=owner_id,
                chunk_index=draft.chunk_index,
            )
            db.add(row)

        row.heading_path = draft.heading_path
        row.page_start = draft.page_start
        row.page_end = draft.page_end
        row.content = draft.content
        row.search_text = draft.search_text
        row.word_count = draft.word_count
        row.content_sha256 = draft.content_sha256
        row.element_ids_json = list(draft.element_ids)
        row.asset_keys_json = list(draft.asset_keys)
        row.metadata_json = dict(draft.metadata)
        row.embedding_model = embedding_model
        row.embedding = list(vector)

    for idx, old_row in existing_by_idx.items():
        if idx not in seen_indices:
            db.delete(old_row)

    db.flush()
    return len(seen_indices)


def search_semantic(
    db: Session,
    *,
    workspace_id: str,
    query_embedding: Sequence[float],
    top_k: int = 20,
    document_ids: Sequence[str] | None = None,
) -> list[tuple[DocumentChunk, float]]:
    """Return top_k chunks ranked by cosine similarity inside ONE workspace."""
    if top_k <= 0:
        return []

    if _is_postgres(db):
        distance = DocumentChunk.embedding.cosine_distance(list(query_embedding))
        stmt = select(DocumentChunk, (1.0 - distance).label("score")).where(
            DocumentChunk.workspace_id == workspace_id
        )
        if document_ids:
            stmt = stmt.where(DocumentChunk.document_id.in_(list(document_ids)))
        stmt = stmt.order_by(distance.asc()).limit(top_k)
        return [(row[0], float(row[1])) for row in db.execute(stmt).all()]

    # SQLite fallback for offline unit tests
    stmt = select(DocumentChunk).where(DocumentChunk.workspace_id == workspace_id)
    if document_ids:
        stmt = stmt.where(DocumentChunk.document_id.in_(list(document_ids)))
    rows = list(db.execute(stmt).scalars().all())
    scored = [(chunk, _cosine_similarity(query_embedding, chunk.embedding)) for chunk in rows]
    scored.sort(key=lambda item: item[1], reverse=True)
    return scored[:top_k]


def search_keyword(
    db: Session,
    *,
    workspace_id: str,
    query: str,
    top_k: int = 20,
    document_ids: Sequence[str] | None = None,
) -> list[tuple[DocumentChunk, float]]:
    """Return top_k chunks ranked by keyword relevance inside ONE workspace."""
    if top_k <= 0 or not query.strip():
        return []

    if _is_postgres(db):
        ts_vector = func.to_tsvector("english", DocumentChunk.search_text)
        ts_query = func.plainto_tsquery("english", query)
        rank = func.ts_rank_cd(ts_vector, ts_query).label("rank")
        stmt = select(DocumentChunk, rank).where(
            DocumentChunk.workspace_id == workspace_id,
            ts_vector.op("@@")(ts_query),
        )
        if document_ids:
            stmt = stmt.where(DocumentChunk.document_id.in_(list(document_ids)))
        stmt = stmt.order_by(rank.desc()).limit(top_k)
        return [(row[0], float(row[1])) for row in db.execute(stmt).all()]

    # SQLite fallback: exact token overlap scoring (keeps hyphens like SYN-ACK intact)
    q_tokens = set(_tokenize_for_keyword(query))
    if not q_tokens:
        return []
    # Also add split sub-tokens so 'syn-ack' matches both 'syn-ack' and 'syn'/'ack'
    expanded = set(q_tokens)
    for tok in q_tokens:
        if "-" in tok or "_" in tok:
            for part in re.split(r"[-_]", tok):
                if len(part) >= 2:
                    expanded.add(part)

    stmt = select(DocumentChunk).where(DocumentChunk.workspace_id == workspace_id)
    if document_ids:
        stmt = stmt.where(DocumentChunk.document_id.in_(list(document_ids)))
    rows = list(db.execute(stmt).scalars().all())
    scored: list[tuple[DocumentChunk, float]] = []
    for chunk in rows:
        doc_tokens = _tokenize_for_keyword(chunk.search_text)
        if not doc_tokens:
            continue
        doc_set = set(doc_tokens)
        exact_hits = len(q_tokens & doc_set)
        expanded_hits = len(expanded & doc_set)
        if expanded_hits == 0:
            continue
        tf_boost = sum(doc_tokens.count(tok) for tok in q_tokens) / max(1, len(doc_tokens))
        score = exact_hits * 2.0 + (expanded_hits - exact_hits) * 0.5 + min(tf_boost, 1.0)
        scored.append((chunk, score))

    scored.sort(key=lambda item: item[1], reverse=True)
    return scored[:top_k]


def fetch_neighbor_chunks(
    db: Session,
    *,
    workspace_id: str,
    document_id: str,
    chunk_index: int,
    radius: int = 1,
) -> list[DocumentChunk]:
    if radius <= 0:
        return []
    stmt = (
        select(DocumentChunk)
        .where(
            DocumentChunk.workspace_id == workspace_id,
            DocumentChunk.document_id == document_id,
            DocumentChunk.chunk_index >= chunk_index - radius,
            DocumentChunk.chunk_index <= chunk_index + radius,
        )
        .order_by(DocumentChunk.chunk_index.asc())
    )
    return list(db.execute(stmt).scalars().all())


def get_document_filenames(
    db: Session,
    *,
    workspace_id: str,
    document_ids: Sequence[str],
) -> dict[str, str]:
    if not document_ids:
        return {}
    rows = db.execute(
        select(Document.id, Document.filename).where(
            Document.workspace_id == workspace_id,
            Document.id.in_(list(document_ids)),
        )
    ).all()
    return {row[0]: row[1] for row in rows}
