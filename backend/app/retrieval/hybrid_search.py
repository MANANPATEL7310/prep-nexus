"""Workspace-isolated hybrid retrieval combining pgvector cosine + keyword search via RRF."""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from backend.app.models.chunk import DocumentChunk
from backend.app.providers.ai_gateway import AIGateway
from backend.app.repositories import vector_repository as vec_repo

DEFAULT_RRF_K = 60


@dataclass(frozen=True)
class HybridSearchHit:
    chunk: DocumentChunk
    filename: str
    citation_label: str
    rrf_score: float
    semantic_score: float | None = None
    keyword_score: float | None = None
    semantic_rank: int | None = None
    keyword_rank: int | None = None


def format_citation_label(
    filename: str,
    page_start: int | None,
    page_end: int | None,
) -> str:
    if page_start is None:
        return filename
    if page_end is None or page_end == page_start:
        return f"{filename} · p.{page_start}"
    return f"{filename} · p.{page_start}-{page_end}"


def fuse_rrf(
    semantic_results: Sequence[tuple[DocumentChunk, float]],
    keyword_results: Sequence[tuple[DocumentChunk, float]],
    *,
    rrf_k: int = DEFAULT_RRF_K,
    semantic_weight: float = 1.0,
    keyword_weight: float = 1.0,
    top_k: int = 8,
    filenames: dict[str, str] | None = None,
) -> list[HybridSearchHit]:
    """Merge semantic and keyword rankings using Reciprocal Rank Fusion (default k=60, equal weights)."""
    chunk_by_id: dict[str, DocumentChunk] = {}
    scores: dict[str, float] = {}
    sem_score: dict[str, float] = {}
    kw_score: dict[str, float] = {}
    sem_rank: dict[str, int] = {}
    kw_rank: dict[str, int] = {}

    for rank, (chunk, score) in enumerate(semantic_results, start=1):
        chunk_by_id[chunk.id] = chunk
        scores[chunk.id] = scores.get(chunk.id, 0.0) + semantic_weight / (rrf_k + rank)
        sem_score[chunk.id] = score
        sem_rank[chunk.id] = rank

    for rank, (chunk, score) in enumerate(keyword_results, start=1):
        chunk_by_id[chunk.id] = chunk
        scores[chunk.id] = scores.get(chunk.id, 0.0) + keyword_weight / (rrf_k + rank)
        kw_score[chunk.id] = score
        kw_rank[chunk.id] = rank

    name_map = filenames or {}
    ranked_ids = sorted(
        scores.keys(),
        key=lambda cid: (
            -scores[cid],
            -(kw_score.get(cid, 0.0)),
            -(sem_score.get(cid, -1.0)),
            cid,
        ),
    )

    hits: list[HybridSearchHit] = []
    for cid in ranked_ids[:top_k]:
        chunk = chunk_by_id[cid]
        fname = name_map.get(chunk.document_id, chunk.document_id)
        hits.append(
            HybridSearchHit(
                chunk=chunk,
                filename=fname,
                citation_label=format_citation_label(fname, chunk.page_start, chunk.page_end),
                rrf_score=scores[cid],
                semantic_score=sem_score.get(cid),
                keyword_score=kw_score.get(cid),
                semantic_rank=sem_rank.get(cid),
                keyword_rank=kw_rank.get(cid),
            )
        )
    return hits


def hybrid_search(
    db: Session,
    *,
    workspace_id: str,
    query: str,
    ai_gateway: AIGateway,
    owner_id: str | None = None,
    top_k: int = 8,
    candidate_k: int = 20,
    rrf_k: int = DEFAULT_RRF_K,
    semantic_weight: float = 1.0,
    keyword_weight: float = 1.0,
    document_ids: Sequence[str] | None = None,
) -> list[HybridSearchHit]:
    """Run keyword + 512-dim pgvector semantic search inside ONE workspace and fuse via RRF."""
    cleaned = query.strip()
    if not cleaned or top_k <= 0:
        return []

    emb = ai_gateway.embed_texts(
        [cleaned],
        input_type="query",
        task_type="retrieval",
        db=db,
        owner_id=owner_id,
        workspace_id=workspace_id,
    )
    query_vec = emb.embeddings[0]

    sem_hits = vec_repo.search_semantic(
        db,
        workspace_id=workspace_id,
        query_embedding=query_vec,
        top_k=candidate_k,
        document_ids=document_ids,
    )
    kw_hits = vec_repo.search_keyword(
        db,
        workspace_id=workspace_id,
        query=cleaned,
        top_k=candidate_k,
        document_ids=document_ids,
    )

    doc_ids = list({c.document_id for c, _ in sem_hits} | {c.document_id for c, _ in kw_hits})
    filenames = vec_repo.get_document_filenames(
        db,
        workspace_id=workspace_id,
        document_ids=doc_ids,
    )
    return fuse_rrf(
        sem_hits,
        kw_hits,
        rrf_k=rrf_k,
        semantic_weight=semantic_weight,
        keyword_weight=keyword_weight,
        top_k=top_k,
        filenames=filenames,
    )
