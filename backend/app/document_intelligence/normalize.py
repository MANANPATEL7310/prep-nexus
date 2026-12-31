"""Normalize parser-specific raw blocks into validated Document IR v1.0."""

from dataclasses import dataclass, field
from typing import Any

from backend.app.schemas.document_ir import (
    BoundingBox,
    DocumentElement,
    DocumentIR,
    DocumentPage,
    DocumentRole,
    DocumentWarning,
    ElementRelationship,
    ElementType,
    ExtractionMethod,
    PageDimensions,
    TableData,
    VisualAsset,
)


@dataclass
class RawBlock:
    """Format-agnostic extracted block before IDs, order, and hierarchy assignment."""

    type: ElementType
    text: str | None = None
    heading_level: int | None = None
    bbox: BoundingBox | None = None
    asset_id: str | None = None
    table: TableData | None = None
    language: str | None = None
    extraction_method: ExtractionMethod = "unknown"
    confidence: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class RawPage:
    """Single extracted page, slide, or image sheet."""

    page_number: int
    blocks: list[RawBlock] = field(default_factory=list)
    page_label: str | None = None
    dimensions: PageDimensions | None = None
    is_scanned: bool = False
    warnings: list[DocumentWarning] = field(default_factory=list)


@dataclass
class RawDocument:
    """Intermediate output returned by every format-specific parser."""

    document_id: str
    filename: str
    file_type: str
    role: DocumentRole = "faculty_material"
    sha256: str | None = None
    pages: list[RawPage] = field(default_factory=list)
    assets: list[VisualAsset] = field(default_factory=list)
    relationships: list[ElementRelationship] = field(default_factory=list)
    warnings: list[DocumentWarning] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


def normalize_document(raw: RawDocument) -> DocumentIR:
    """Assign unique element IDs, reading order, and heading parent hierarchy."""
    sorted_pages = sorted(raw.pages, key=lambda p: p.page_number)
    ir_pages: list[DocumentPage] = []

    # Stack of (heading_level, element_id) kept across pages so sections spanning
    # multiple pages/slides retain accurate parent_id references.
    heading_stack: list[tuple[int, str]] = []

    for rpage in sorted_pages:
        elements: list[DocumentElement] = []
        order = 0
        for block in rpage.blocks:
            order += 1
            el_id = f"{raw.document_id}_p{rpage.page_number}_e{order}"

            if block.type == "heading" and block.heading_level is not None:
                while heading_stack and heading_stack[-1][0] >= block.heading_level:
                    heading_stack.pop()
                parent_id = heading_stack[-1][1] if heading_stack else None
                heading_stack.append((block.heading_level, el_id))
            elif block.type in ("header", "footer"):
                parent_id = None
            else:
                parent_id = heading_stack[-1][1] if heading_stack else None

            elements.append(
                DocumentElement(
                    id=el_id,
                    type=block.type,
                    page_number=rpage.page_number,
                    order=order,
                    text=block.text,
                    heading_level=block.heading_level,
                    parent_id=parent_id,
                    bbox=block.bbox,
                    asset_id=block.asset_id,
                    table=block.table,
                    language=block.language,
                    extraction_method=block.extraction_method,
                    confidence=block.confidence,
                    metadata=dict(block.metadata),
                )
            )

        ir_pages.append(
            DocumentPage(
                page_number=rpage.page_number,
                page_label=rpage.page_label,
                dimensions=rpage.dimensions,
                is_scanned=rpage.is_scanned,
                elements=elements,
                warnings=list(rpage.warnings),
            )
        )

    return DocumentIR(
        document_id=raw.document_id,
        filename=raw.filename,
        file_type=raw.file_type,
        role=raw.role,
        sha256=raw.sha256,
        page_count=len(ir_pages),
        pages=ir_pages,
        assets=list(raw.assets),
        relationships=list(raw.relationships),
        warnings=list(raw.warnings),
        metadata=dict(raw.metadata),
    )
