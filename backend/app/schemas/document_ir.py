"""Document Intermediate Representation (Document IR v1.0) schemas.

All parsers normalize their output into these validated Pydantic models so
downstream phases (retrieval, topic organization, exam analysis, generation,
rendering, and chat) stay independent of source file formats.
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION = "1.0"

DocumentRole = Literal["faculty_material", "past_paper", "syllabus"]

ElementType = Literal[
    "heading",
    "paragraph",
    "list_item",
    "table",
    "equation",
    "code",
    "image",
    "diagram",
    "caption",
    "header",
    "footer",
]

RelationshipType = Literal[
    "caption_of",
    "explains",
    "references",
    "continues",
    "illustrates",
]

ExtractionMethod = Literal[
    "native_text",
    "pdf_pymupdf",
    "pdf_pdfplumber",
    "pptx_python_pptx",
    "docx_python_docx",
    "ocr_tesseract",
    "rendered_slide",
    "unknown",
]

WarningSeverity = Literal["info", "warning", "error"]
DimensionUnit = Literal["pt", "px", "emu", "chars"]
AssetSource = Literal["embedded", "page_crop", "rendered_slide"]


class BoundingBox(BaseModel):
    """Normalized [0.0, 1.0] coordinates with origin at top-left."""

    model_config = ConfigDict(extra="forbid")

    x0: float = Field(ge=0.0, le=1.0)
    y0: float = Field(ge=0.0, le=1.0)
    x1: float = Field(ge=0.0, le=1.0)
    y1: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_bounds(self) -> "BoundingBox":
        if self.x1 < self.x0:
            raise ValueError(f"bbox x1 ({self.x1}) must be >= x0 ({self.x0})")
        if self.y1 < self.y0:
            raise ValueError(f"bbox y1 ({self.y1}) must be >= y0 ({self.y0})")
        return self


class PageDimensions(BaseModel):
    """Original page, slide, or image dimensions."""

    model_config = ConfigDict(extra="forbid")

    width: float = Field(gt=0.0)
    height: float = Field(gt=0.0)
    unit: DimensionUnit = "pt"


class TableData(BaseModel):
    """Structured table representation preserving headers and rows."""

    model_config = ConfigDict(extra="forbid")

    headers: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    caption: str | None = None


class DocumentWarning(BaseModel):
    """Non-fatal or diagnostic issue recorded during extraction."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    severity: WarningSeverity = "warning"
    page_number: int | None = Field(default=None, ge=1)
    element_id: str | None = None


class VisualAsset(BaseModel):
    """Extracted image, cropped compound diagram, or rendered slide."""

    model_config = ConfigDict(extra="forbid")

    asset_id: str = Field(min_length=1)
    local_path: str = Field(min_length=1)
    storage_key: str | None = None
    mime_type: str = "image/png"
    width_px: int | None = Field(default=None, gt=0)
    height_px: int | None = Field(default=None, gt=0)
    page_number: int = Field(ge=1)
    bbox: BoundingBox | None = None
    source: AssetSource = "embedded"
    sha256: str | None = None


class DocumentElement(BaseModel):
    """Single atomic unit of content on a page or slide."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    type: ElementType
    page_number: int = Field(ge=1)
    order: int = Field(ge=1)
    text: str | None = None
    heading_level: int | None = Field(default=None, ge=1, le=6)
    parent_id: str | None = None
    bbox: BoundingBox | None = None
    asset_id: str | None = None
    table: TableData | None = None
    language: str | None = None
    extraction_method: ExtractionMethod = "unknown"
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ElementRelationship(BaseModel):
    """Directed labelled edge linking two elements in the same document."""

    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(min_length=1)
    target_id: str = Field(min_length=1)
    type: RelationshipType
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    reason: str | None = None


class DocumentPage(BaseModel):
    """Normalized page, slide, or image sheet containing ordered elements."""

    model_config = ConfigDict(extra="forbid")

    page_number: int = Field(ge=1)
    page_label: str | None = None
    dimensions: PageDimensions | None = None
    is_scanned: bool = False
    elements: list[DocumentElement] = Field(default_factory=list)
    warnings: list[DocumentWarning] = Field(default_factory=list)


class DocumentIR(BaseModel):
    """Top-level normalized representation of a single uploaded document."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION
    document_id: str = Field(min_length=1)
    filename: str = Field(min_length=1)
    file_type: str = Field(min_length=1)
    role: DocumentRole = "faculty_material"
    sha256: str | None = None
    page_count: int = Field(ge=0)
    pages: list[DocumentPage] = Field(default_factory=list)
    assets: list[VisualAsset] = Field(default_factory=list)
    relationships: list[ElementRelationship] = Field(default_factory=list)
    warnings: list[DocumentWarning] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
