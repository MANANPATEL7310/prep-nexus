"""Document indexing: section-aware chunking + SHA-256 skip-unchanged batched embeddings."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.exceptions import NotFoundError
from backend.app.models.element import DocumentElement as ORMElement
from backend.app.providers.ai_gateway import AIGateway
from backend.app.repositories import document_repository as doc_repo
from backend.app.repositories import vector_repository as vec_repo
from backend.app.retrieval.chunking import (
    DEFAULT_MAX_WORDS,
    DEFAULT_OVERLAP_ELEMENTS,
    ChunkDraft,
    build_chunks_from_elements,
)


@dataclass(frozen=True)
class IndexingSummary:
    document_id: str
    workspace_id: str
    total_chunks: int
    embedded_chunks: int
    reused_chunks: int
    embedding_model: str


def index_document_chunks(
    db: Session,
    *,
    document_id: str,
    workspace_id: str,
    ai_gateway: AIGateway,
    max_words: int = DEFAULT_MAX_WORDS,
    overlap_elements: int = DEFAULT_OVERLAP_ELEMENTS,
    force_reembed: bool = False,
) -> IndexingSummary:
    """Chunk a document's extracted elements and store 512-dim embeddings idempotently."""
    doc = doc_repo.get_document_by_id(db, document_id)
    if doc is None or doc.workspace_id != workspace_id or doc.status == "deleted":
        raise NotFoundError(f"Document '{document_id}' not found in workspace '{workspace_id}'.")

    elements = list(
        db.execute(
            select(ORMElement)
            .where(
                ORMElement.document_id == doc.id,
                ORMElement.workspace_id == workspace_id,
            )
            .order_by(ORMElement.reading_order.asc())
        )
        .scalars()
        .all()
    )
    drafts = [
        d
        for d in build_chunks_from_elements(
            elements,
            max_words=max_words,
            overlap_elements=overlap_elements,
        )
        if d.content and d.content.strip()
    ]
    if not drafts:
        vec_repo.upsert_document_chunks(
            db,
            workspace_id=workspace_id,
            document_id=doc.id,
            owner_id=doc.owner_id,
            drafts_and_vectors=[],
        )
        db.commit()
        return IndexingSummary(
            document_id=doc.id,
            workspace_id=workspace_id,
            total_chunks=0,
            embedded_chunks=0,
            reused_chunks=0,
            embedding_model="Qwen/Qwen3-Embedding-0.6B",
        )

    existing_by_sha: dict[str, tuple[list[float], str]] = {}
    if not force_reembed:
        existing_chunks = vec_repo.list_document_chunks(
            db,
            document_id=doc.id,
            workspace_id=workspace_id,
        )
        for ch in existing_chunks:
            if ch.content_sha256 and ch.embedding:
                existing_by_sha[ch.content_sha256] = (list(ch.embedding), ch.embedding_model)

    to_embed: list[tuple[int, ChunkDraft]] = []
    vectors: dict[int, list[float]] = {}
    reused_count = 0
    model_name = "Qwen/Qwen3-Embedding-0.6B"

    for i, draft in enumerate(drafts):
        cached = existing_by_sha.get(draft.content_sha256)
        if cached is not None:
            vectors[i] = cached[0]
            model_name = cached[1]
            reused_count += 1
        else:
            to_embed.append((i, draft))

    embedded_count = 0
    if to_embed:
        texts = [draft.content for _i, draft in to_embed]
        emb_result = ai_gateway.embed_texts(
            texts,
            input_type="document",
            task_type="indexing",
            db=db,
            owner_id=doc.owner_id,
            workspace_id=workspace_id,
        )
        model_name = emb_result.model
        if len(emb_result.embeddings) != len(to_embed):
            raise ValueError(
                f"Embedding count mismatch: expected {len(to_embed)}, got {len(emb_result.embeddings)}."
            )
        for (idx, _draft), vec in zip(to_embed, emb_result.embeddings):
            vectors[idx] = vec
        embedded_count = len(to_embed)

    pairs = [(draft, vectors[i]) for i, draft in enumerate(drafts)]
    vec_repo.upsert_document_chunks(
        db,
        workspace_id=workspace_id,
        document_id=doc.id,
        owner_id=doc.owner_id,
        drafts_and_vectors=pairs,
        embedding_model=model_name,
    )
    db.commit()

    return IndexingSummary(
        document_id=doc.id,
        workspace_id=workspace_id,
        total_chunks=len(drafts),
        embedded_chunks=embedded_count,
        reused_chunks=reused_count,
        embedding_model=model_name,
    )
