"""Evidence packet builder combining hybrid hits, neighbor context, figures, and citations."""

from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from backend.app.models.chunk import DocumentChunk
from backend.app.repositories import vector_repository as vec_repo
from backend.app.retrieval.hybrid_search import HybridSearchHit, format_citation_label

DEFAULT_CONTEXT_MAX_WORDS = 2400


@dataclass(frozen=True)
class CitationEntry:
    source_number: int
    chunk_id: str
    document_id: str
    filename: str
    citation_label: str
    heading_path: str | None
    page_start: int | None
    page_end: int | None
    element_ids: list[str] = field(default_factory=list)
    asset_keys: list[str] = field(default_factory=list)
    is_neighbor: bool = False


@dataclass(frozen=True)
class EvidenceContext:
    formatted_text: str
    citations: list[CitationEntry] = field(default_factory=list)
    asset_keys: list[str] = field(default_factory=list)
    total_words: int = 0


def build_context(
    db: Session,
    *,
    workspace_id: str,
    hits: Sequence[HybridSearchHit],
    max_words: int = DEFAULT_CONTEXT_MAX_WORDS,
    neighbor_radius: int = 0,
) -> EvidenceContext:
    """Assemble token-budgeted, cited evidence text and unique figure keys for LLM prompts."""
    if not hits:
        return EvidenceContext(formatted_text="", citations=[], asset_keys=[], total_words=0)

    selected: list[tuple[DocumentChunk, str, bool]] = []  # (chunk, filename, is_neighbor)
    seen_chunk_ids: set[str] = set()

    for hit in hits:
        if hit.chunk.id not in seen_chunk_ids:
            seen_chunk_ids.add(hit.chunk.id)
            selected.append((hit.chunk, hit.filename, False))
        if neighbor_radius > 0:
            neighbors = vec_repo.fetch_neighbor_chunks(
                db,
                workspace_id=workspace_id,
                document_id=hit.chunk.document_id,
                chunk_index=hit.chunk.chunk_index,
                radius=neighbor_radius,
            )
            for nb in neighbors:
                if nb.id not in seen_chunk_ids:
                    seen_chunk_ids.add(nb.id)
                    selected.append((nb, hit.filename, True))

    blocks: list[str] = []
    citations: list[CitationEntry] = []
    all_assets: list[str] = []
    seen_assets: set[str] = set()
    used_words = 0

    for chunk, filename, is_neighbor in selected:
        chunk_words = chunk.word_count or len(chunk.content.split())
        if blocks and used_words + chunk_words > max_words:
            # Skip neighbors first or stop cleanly once budget is reached
            if is_neighbor:
                continue
            break

        source_num = len(citations) + 1
        label = format_citation_label(filename, chunk.page_start, chunk.page_end)
        header = f"[Source {source_num}: {label}"
        if chunk.heading_path:
            header += f" | {chunk.heading_path}"
        header += "]"

        blocks.append(f"{header}\n{chunk.content}")
        used_words += chunk_words

        chunk_assets = list(chunk.asset_keys_json or [])
        for key in chunk_assets:
            if key not in seen_assets:
                seen_assets.add(key)
                all_assets.append(key)

        citations.append(
            CitationEntry(
                source_number=source_num,
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                filename=filename,
                citation_label=label,
                heading_path=chunk.heading_path,
                page_start=chunk.page_start,
                page_end=chunk.page_end,
                element_ids=list(chunk.element_ids_json or []),
                asset_keys=chunk_assets,
                is_neighbor=is_neighbor,
            )
        )

    return EvidenceContext(
        formatted_text="\n\n---\n\n".join(blocks),
        citations=citations,
        asset_keys=all_assets,
        total_words=used_words,
    )
