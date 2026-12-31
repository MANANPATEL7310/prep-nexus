"""Unit tests for Document IR v1.0 schema and integrity validator."""

import pytest
from pydantic import ValidationError

from backend.app.document_intelligence.validation import validate_document_ir
from backend.app.schemas.document_ir import (
    BoundingBox,
    DocumentElement,
    DocumentIR,
    DocumentPage,
    ElementRelationship,
    PageDimensions,
    TableData,
    VisualAsset,
)


def _sample_valid_doc() -> DocumentIR:
    return DocumentIR(
        document_id="doc_001",
        filename="Unit3_RPC.pptx",
        file_type="pptx",
        role="faculty_material",
        page_count=1,
        pages=[
            DocumentPage(
                page_number=1,
                page_label="Slide 1",
                dimensions=PageDimensions(width=960, height=540, unit="pt"),
                elements=[
                    DocumentElement(
                        id="el_1",
                        type="heading",
                        page_number=1,
                        order=1,
                        text="RPC Architecture",
                        heading_level=1,
                        extraction_method="pptx_python_pptx",
                    ),
                    DocumentElement(
                        id="el_2",
                        type="paragraph",
                        page_number=1,
                        order=2,
                        text="Client stub packs arguments into a message.",
                        parent_id="el_1",
                        extraction_method="pptx_python_pptx",
                    ),
                    DocumentElement(
                        id="el_3",
                        type="image",
                        page_number=1,
                        order=3,
                        asset_id="asset_1",
                        bbox=BoundingBox(x0=0.1, y0=0.3, x1=0.8, y1=0.85),
                        extraction_method="pptx_python_pptx",
                    ),
                    DocumentElement(
                        id="el_4",
                        type="caption",
                        page_number=1,
                        order=4,
                        text="Fig 3.1: Client and Server Stubs",
                        extraction_method="pptx_python_pptx",
                    ),
                    DocumentElement(
                        id="el_5",
                        type="table",
                        page_number=1,
                        order=5,
                        table=TableData(
                            headers=["Component", "Role"],
                            rows=[["Client Stub", "Marshals arguments"]],
                        ),
                        extraction_method="pptx_python_pptx",
                    ),
                ],
            )
        ],
        assets=[
            VisualAsset(
                asset_id="asset_1",
                local_path="local_data/extracted/doc_001/slide1_fig1.png",
                page_number=1,
                bbox=BoundingBox(x0=0.1, y0=0.3, x1=0.8, y1=0.85),
            )
        ],
        relationships=[
            ElementRelationship(
                source_id="el_4", target_id="el_3", type="caption_of", confidence=0.95
            ),
            ElementRelationship(
                source_id="el_2", target_id="el_3", type="explains"
            ),
        ],
    )


def test_valid_document_ir_passes() -> None:
    report = validate_document_ir(_sample_valid_doc())
    assert report.is_valid
    assert report.errors == []
    assert report.warnings == []


def test_bbox_rejects_out_of_range_and_inverted_bounds() -> None:
    with pytest.raises(ValidationError):
        BoundingBox(x0=-0.1, y0=0.0, x1=0.5, y1=0.5)
    with pytest.raises(ValidationError):
        BoundingBox(x0=0.0, y0=0.0, x1=1.2, y1=0.5)
    with pytest.raises(ValidationError):
        BoundingBox(x0=0.7, y0=0.2, x1=0.3, y1=0.8)


def test_detects_duplicate_element_ids_and_order_violations() -> None:
    doc = DocumentIR(
        document_id="doc_dup",
        filename="dup.txt",
        file_type="txt",
        page_count=2,
        pages=[
            DocumentPage(
                page_number=1,
                elements=[
                    DocumentElement(id="el_1", type="paragraph", page_number=1, order=2, text="A"),
                    DocumentElement(id="el_2", type="paragraph", page_number=1, order=1, text="B"),
                ],
            ),
            DocumentPage(
                page_number=2,
                elements=[
                    DocumentElement(id="el_1", type="paragraph", page_number=2, order=1, text="C"),
                ],
            ),
        ],
    )
    codes = {e.code for e in validate_document_ir(doc).errors}
    assert "duplicate_element_id" in codes
    assert "element_order_invalid" in codes


def test_detects_page_count_mismatch_and_bad_page_order() -> None:
    doc = DocumentIR(
        document_id="doc_pages",
        filename="pages.pdf",
        file_type="pdf",
        page_count=3,
        pages=[
            DocumentPage(page_number=2, elements=[]),
            DocumentPage(page_number=1, elements=[]),
        ],
    )
    report = validate_document_ir(doc)
    err_codes = {e.code for e in report.errors}
    warn_codes = {w.code for w in report.warnings}
    assert "page_count_mismatch" in err_codes
    assert "page_order_invalid" in err_codes
    assert "empty_page" in warn_codes


def test_detects_dangling_asset_parent_and_relationship_links() -> None:
    doc = _sample_valid_doc()
    doc.pages[0].elements[1].parent_id = "missing_parent"
    doc.pages[0].elements[2].asset_id = "missing_asset"
    doc.relationships.append(
        ElementRelationship(source_id="el_1", target_id="missing_target", type="references")
    )
    doc.relationships.append(
        ElementRelationship(source_id="el_1", target_id="el_1", type="explains")
    )
    report = validate_document_ir(doc)
    err_codes = {e.code for e in report.errors}
    warn_codes = {w.code for w in report.warnings}
    assert "dangling_parent_ref" in err_codes
    assert "dangling_asset_ref" in err_codes
    assert "dangling_relationship_target" in err_codes
    assert "self_relationship" in err_codes
    assert "orphan_asset" in warn_codes


def test_detects_missing_asset_on_visual_and_low_ocr_warning() -> None:
    doc = DocumentIR(
        document_id="doc_scan",
        filename="scan.jpg",
        file_type="jpg",
        page_count=1,
        pages=[
            DocumentPage(
                page_number=1,
                is_scanned=True,
                elements=[
                    DocumentElement(
                        id="el_1",
                        type="diagram",
                        page_number=1,
                        order=1,
                    ),
                    DocumentElement(
                        id="el_2",
                        type="paragraph",
                        page_number=1,
                        order=2,
                        text="blurry text",
                        extraction_method="ocr_tesseract",
                        confidence=0.42,
                    ),
                ],
            )
        ],
    )
    report = validate_document_ir(doc)
    err_codes = {e.code for e in report.errors}
    warn_codes = {w.code for w in report.warnings}
    assert "missing_asset_ref" in err_codes
    assert "low_ocr_confidence" in warn_codes
