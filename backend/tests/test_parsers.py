"""Unit tests for Phase 2 parsers, normalization, relationships, and pipeline."""

import json
import struct
import zlib
from pathlib import Path

import pytest

from backend.app.document_intelligence.pipeline import process_document
from backend.app.utils.file_types import UnsupportedFileTypeError, detect_file_type


def _make_png_bytes(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """Create a valid solid-color PNG purely with stdlib (no Pillow required)."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    raw_rows = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw_rows))
        + chunk(b"IEND", b"")
    )


def test_markdown_parser_preserves_hierarchy_code_lists_and_table(tmp_path: Path) -> None:
    md_file = tmp_path / "unit3_rpc.md"
    md_file.write_text(
        """# Unit 3: Remote Procedure Call

Introduction to RPC concepts.

## Architecture

- Client stub marshals parameters
- Server stub unmarshals parameters

1. Client calls stub
2. Runtime sends packet

```python
def call_rpc(name, args):
    return {"method": name, "args": args}
```

| Component | Responsibility |
| --- | --- |
| Client Stub | Packs arguments |
| Server Stub | Unpacks arguments |
""",
        encoding="utf-8",
    )

    out_dir = tmp_path / "out"
    doc_ir, report = process_document(
        md_file,
        role="faculty_material",
        document_id="doc_md_1",
        output_dir=out_dir,
        save_output=True,
    )

    assert report.is_valid
    assert doc_ir.file_type == "md"
    assert doc_ir.page_count == 1

    elements = doc_ir.pages[0].elements
    types = [el.type for el in elements]
    assert types == [
        "heading",
        "paragraph",
        "heading",
        "list_item",
        "list_item",
        "list_item",
        "list_item",
        "code",
        "table",
    ]

    h1 = elements[0]
    intro = elements[1]
    h2 = elements[2]
    code = elements[7]
    table = elements[8]

    assert h1.heading_level == 1 and h1.parent_id is None
    assert intro.parent_id == h1.id
    assert h2.heading_level == 2 and h2.parent_id == h1.id
    assert code.language == "python" and code.parent_id == h2.id
    assert table.table is not None
    assert table.table.headers == ["Component", "Responsibility"]
    assert table.table.rows == [
        ["Client Stub", "Packs arguments"],
        ["Server Stub", "Unpacks arguments"],
    ]

    saved_json = out_dir / "ir" / "doc_md_1.json"
    assert saved_json.exists()
    loaded = json.loads(saved_json.read_text(encoding="utf-8"))
    assert loaded["document_id"] == "doc_md_1"
    assert loaded["schema_version"] == "1.0"


def test_txt_parser_handles_headings_paragraphs_and_lists(tmp_path: Path) -> None:
    txt_file = tmp_path / "syllabus.txt"
    txt_file.write_text(
        """Unit 1: Distributed Systems

Overview of distributed computing models.

- Message passing
- Shared memory
1. Fault tolerance
""",
        encoding="utf-8",
    )

    doc_ir, report = process_document(txt_file, role="syllabus", document_id="doc_txt_1")
    assert report.is_valid
    assert doc_ir.role == "syllabus"
    elements = doc_ir.pages[0].elements
    assert [e.type for e in elements] == [
        "heading",
        "paragraph",
        "list_item",
        "list_item",
        "list_item",
    ]
    assert elements[0].text == "Unit 1: Distributed Systems"
    assert elements[1].parent_id == elements[0].id


def test_txt_parser_warns_on_empty_and_invalid_utf8(tmp_path: Path) -> None:
    empty_file = tmp_path / "empty.txt"
    empty_file.write_text("   \n\n  ", encoding="utf-8")
    doc_empty, report_empty = process_document(empty_file, document_id="doc_empty")
    assert report_empty.is_valid
    assert any(w.code == "empty_text_file" for w in doc_empty.warnings)
    assert any(w.code == "empty_page" for w in report_empty.warnings)

    bad_utf8 = tmp_path / "bad.txt"
    bad_utf8.write_bytes(b"Hello \xff world")
    doc_bad, report_bad = process_document(bad_utf8, document_id="doc_bad")
    assert report_bad.is_valid
    assert any(w.code == "decoding_warning" for w in doc_bad.warnings)


def test_digital_pdf_extracts_text_table_images_and_relationships(tmp_path: Path) -> None:
    import pymupdf

    pdf_path = tmp_path / "unit3.pdf"
    diagram_png = _make_png_bytes(160, 120, (30, 120, 200))
    tiny_icon = _make_png_bytes(24, 24, (200, 30, 30))

    doc = pymupdf.open()

    # Page 1: Heading, intro, diagram, caption, tiny icon, unfinished paragraph
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((50, 70), "RPC Architecture", fontsize=22, fontname="helv")
    p1.insert_text(
        (50, 115),
        "As shown in Fig. 1, stubs hide network details.",
        fontsize=11,
        fontname="helv",
    )
    p1.insert_image(pymupdf.Rect(50, 150, 250, 300), stream=diagram_png)
    p1.insert_text((50, 325), "Fig. 1: Client and server stub flow.", fontsize=10, fontname="helv")
    p1.insert_text(
        (50, 380),
        "The client stub packs the call parameters into a message",
        fontsize=11,
        fontname="helv",
    )
    p1.insert_image(pymupdf.Rect(520, 20, 544, 44), stream=tiny_icon)

    # Page 2: Continued paragraph + duplicate diagram (deduplicated!) + drawn table
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((50, 70), "and transmits them to the server runtime.", fontsize=11, fontname="helv")
    p2.insert_image(pymupdf.Rect(50, 110, 250, 260), stream=diagram_png)

    # Simple 2x2 bordered table for pdfplumber
    xs = [50, 220, 450]
    ys = [300, 330, 360]
    for y in ys:
        p2.draw_line((xs[0], y), (xs[-1], y))
    for x in xs:
        p2.draw_line((x, ys[0]), (x, ys[-1]))
    p2.insert_text((58, 320), "Component", fontsize=10, fontname="helv")
    p2.insert_text((228, 320), "Role", fontsize=10, fontname="helv")
    p2.insert_text((58, 350), "Client Stub", fontsize=10, fontname="helv")
    p2.insert_text((228, 350), "Marshalling", fontsize=10, fontname="helv")

    doc.save(str(pdf_path))
    doc.close()

    out_dir = tmp_path / "pdf_out"
    doc_ir, report = process_document(
        pdf_path,
        role="faculty_material",
        document_id="doc_pdf_1",
        output_dir=out_dir,
        save_output=True,
    )

    assert report.is_valid
    assert doc_ir.page_count == 2
    assert len(doc_ir.assets) == 1  # tiny icon skipped & duplicate image deduplicated!
    assert doc_ir.metadata["skipped_small_images"] == 1
    assert doc_ir.metadata["deduplicated_images"] == 1
    assert Path(doc_ir.assets[0].local_path).exists()

    p1_elements = doc_ir.pages[0].elements
    p1_types = [e.type for e in p1_elements]
    assert "heading" in p1_types
    assert "image" in p1_types
    assert "caption" in p1_types

    p2_tables = [e for e in doc_ir.pages[1].elements if e.type == "table"]
    assert len(p2_tables) == 1
    assert p2_tables[0].table is not None
    assert p2_tables[0].table.headers == ["Component", "Role"]
    assert p2_tables[0].table.rows == [["Client Stub", "Marshalling"]]

    rel_types = {r.type for r in doc_ir.relationships}
    assert "caption_of" in rel_types
    assert "references" in rel_types
    assert "illustrates" in rel_types
    assert "continues" in rel_types


def test_scanned_pdf_page_emits_warning(tmp_path: Path) -> None:
    import pymupdf

    scan_pdf = tmp_path / "scanned.pdf"
    full_page_img = _make_png_bytes(400, 560, (240, 240, 240))
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(pymupdf.Rect(20, 20, 575, 822), stream=full_page_img)
    doc.save(str(scan_pdf))
    doc.close()

    doc_ir, report = process_document(scan_pdf, document_id="doc_scan_pdf")
    assert report.is_valid
    assert doc_ir.pages[0].is_scanned is True
    assert any(w.code == "scanned_page_detected" for w in doc_ir.pages[0].warnings)


def test_pptx_parser_extracts_slides_tables_images_notes_and_links(tmp_path: Path) -> None:
    from io import BytesIO

    from pptx import Presentation
    from pptx.util import Inches

    pptx_path = tmp_path / "unit3_slides.pptx"
    prs = Presentation()
    prs.slide_width = Inches(10)
    prs.slide_height = Inches(7.5)

    blank_layout = prs.slide_layouts[5]  # Title Only
    diagram_png = _make_png_bytes(180, 120, (40, 150, 90))
    tiny_icon = _make_png_bytes(24, 24, (200, 30, 30))

    # Slide 1: Title, bullet list, diagram, caption, tiny icon, speaker notes
    s1 = prs.slides.add_slide(blank_layout)
    assert s1.shapes.title is not None
    s1.shapes.title.text = "RPC Architecture"
    tb = s1.shapes.add_textbox(Inches(0.5), Inches(1.4), Inches(9), Inches(1.2))
    tf = tb.text_frame
    tf.text = "Client stub packs parameters."
    p2 = tf.add_paragraph()
    p2.text = "Server stub unpacks parameters."
    p2.level = 1

    s1.shapes.add_picture(BytesIO(diagram_png), Inches(1), Inches(2.8), width=Inches(3.5))
    cap_box = s1.shapes.add_textbox(Inches(1), Inches(5.3), Inches(5), Inches(0.4))
    cap_box.text_frame.text = "Fig. 1: RPC client-server flow."
    s1.shapes.add_picture(BytesIO(tiny_icon), Inches(9.2), Inches(0.2), width=Inches(0.3))
    assert s1.notes_slide.notes_text_frame is not None
    s1.notes_slide.notes_text_frame.text = "Exam tip: explain marshalling clearly."

    # Slide 2: Title, duplicate image (deduped!), and table
    s2 = prs.slides.add_slide(blank_layout)
    assert s2.shapes.title is not None
    s2.shapes.title.text = "RPC Summary"
    s2.shapes.add_picture(BytesIO(diagram_png), Inches(0.5), Inches(1.5), width=Inches(2.5))
    tbl_shape = s2.shapes.add_table(2, 2, Inches(0.5), Inches(4.2), Inches(6), Inches(1.2))
    tbl = tbl_shape.table
    tbl.cell(0, 0).text = "Step"
    tbl.cell(0, 1).text = "Action"
    tbl.cell(1, 0).text = "1"
    tbl.cell(1, 1).text = "Call Stub"

    prs.save(str(pptx_path))

    out_dir = tmp_path / "pptx_out"
    doc_ir, report = process_document(
        pptx_path,
        role="faculty_material",
        document_id="doc_pptx_1",
        output_dir=out_dir,
        save_output=True,
    )

    assert report.is_valid
    assert doc_ir.file_type == "pptx"
    assert doc_ir.page_count == 2
    assert doc_ir.pages[0].page_label == "Slide 1"
    assert doc_ir.pages[0].dimensions is not None
    assert doc_ir.pages[0].dimensions.unit == "emu"
    assert len(doc_ir.assets) == 1
    assert doc_ir.metadata["skipped_small_images"] == 1
    assert doc_ir.metadata["deduplicated_images"] == 1
    assert Path(doc_ir.assets[0].local_path).exists()

    s1_elements = doc_ir.pages[0].elements
    assert any(e.type == "heading" and e.text == "RPC Architecture" for e in s1_elements)
    assert any(e.type == "image" for e in s1_elements)
    assert any(e.type == "caption" and "Fig. 1" in (e.text or "") for e in s1_elements)
    assert any(
        e.metadata.get("source") == "speaker_notes"
        and "marshalling" in (e.text or "")
        for e in s1_elements
    )

    s2_tables = [e for e in doc_ir.pages[1].elements if e.type == "table"]
    assert len(s2_tables) == 1
    assert s2_tables[0].table is not None
    assert s2_tables[0].table.headers == ["Step", "Action"]
    assert s2_tables[0].table.rows == [["1", "Call Stub"]]

    rel_types = {r.type for r in doc_ir.relationships}
    assert "caption_of" in rel_types
    assert "illustrates" in rel_types


def _make_text_page_png(lines: list[str], width: int = 1200, height: int = 600) -> bytes:
    """Render clean high-contrast text onto a white PNG for real OCR tests."""
    from io import BytesIO

    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (width, height), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    font = None
    for candidate in (
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if Path(candidate).exists():
            font = ImageFont.truetype(candidate, 40)
            break
    if font is None:
        font = ImageFont.load_default()

    y = 60
    for line in lines:
        draw.text((60, y), line, fill=(0, 0, 0), font=font)
        y += 80

    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_image_ocr_extracts_text_and_preserves_asset(tmp_path: Path) -> None:
    from backend.app.document_intelligence.ocr import is_tesseract_available

    if not is_tesseract_available():
        pytest.skip("tesseract binary not installed")

    img_path = tmp_path / "exam_page.png"
    img_path.write_bytes(
        _make_text_page_png(
            [
                "Unit 4: Deadlocks",
                "Mutual exclusion holds resources.",
            ]
        )
    )

    out_dir = tmp_path / "img_out"
    doc_ir, report = process_document(
        img_path,
        role="past_paper",
        document_id="doc_img_1",
        output_dir=out_dir,
        save_output=True,
    )

    assert report.is_valid
    assert doc_ir.file_type == "png"
    assert doc_ir.role == "past_paper"
    assert doc_ir.pages[0].is_scanned is True
    assert len(doc_ir.assets) == 1
    assert Path(doc_ir.assets[0].local_path).exists()

    ocr_text = " ".join(
        e.text or ""
        for e in doc_ir.pages[0].elements
        if e.extraction_method == "ocr_tesseract" and e.text
    ).lower()
    assert "deadlock" in ocr_text
    assert "mutual exclusion" in ocr_text


def test_scanned_pdf_runs_real_ocr_on_image_only_page(tmp_path: Path) -> None:
    import pymupdf

    from backend.app.document_intelligence.ocr import is_tesseract_available

    if not is_tesseract_available():
        pytest.skip("tesseract binary not installed")

    scan_pdf = tmp_path / "scanned_real.pdf"
    page_png = _make_text_page_png(["TCP Three Way Handshake", "SYN SYN-ACK ACK"], 1200, 900)
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(pymupdf.Rect(20, 60, 575, 500), stream=page_png)
    doc.save(str(scan_pdf))
    doc.close()

    doc_ir, report = process_document(scan_pdf, document_id="doc_scan_ocr")
    assert report.is_valid
    assert doc_ir.pages[0].is_scanned is True
    assert any(w.code == "scanned_page_detected" for w in doc_ir.pages[0].warnings)

    ocr_text = " ".join(
        e.text or ""
        for e in doc_ir.pages[0].elements
        if e.extraction_method == "ocr_tesseract" and e.text
    ).lower()
    assert "tcp" in ocr_text
    assert "handshake" in ocr_text


def test_docx_parser_preserves_order_tables_images_and_links(tmp_path: Path) -> None:
    from io import BytesIO

    from docx import Document
    from docx.shared import Inches

    docx_path = tmp_path / "unit5_notes.docx"
    doc = Document()
    doc.add_heading("Distributed Consensus", level=1)
    doc.add_paragraph("Overview of Raft and Paxos algorithms.")
    doc.add_paragraph("Leader election guarantees safety.", style="List Bullet")

    diagram_png = _make_png_bytes(160, 120, (70, 90, 210))
    tiny_icon = _make_png_bytes(24, 24, (200, 30, 30))
    doc.add_picture(BytesIO(diagram_png), width=Inches(3.0))
    doc.add_paragraph("Fig. 1: Leader-follower replication diagram.")
    doc.add_picture(BytesIO(tiny_icon), width=Inches(0.25))

    tbl = doc.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "Role"
    tbl.cell(0, 1).text = "Responsibility"
    tbl.cell(1, 0).text = "Leader"
    tbl.cell(1, 1).text = "Appends log entries"

    doc.save(str(docx_path))

    out_dir = tmp_path / "docx_out"
    doc_ir, report = process_document(
        docx_path,
        role="faculty_material",
        document_id="doc_docx_1",
        output_dir=out_dir,
        save_output=True,
    )

    assert report.is_valid
    assert doc_ir.file_type == "docx"
    assert len(doc_ir.assets) == 1
    assert doc_ir.metadata["skipped_small_images"] == 1
    assert Path(doc_ir.assets[0].local_path).exists()

    elements = doc_ir.pages[0].elements
    assert [e.type for e in elements] == [
        "heading",
        "paragraph",
        "list_item",
        "image",
        "caption",
        "table",
    ]
    assert elements[5].table is not None
    assert elements[5].table.headers == ["Role", "Responsibility"]
    assert elements[5].table.rows == [["Leader", "Appends log entries"]]

    rel_types = {r.type for r in doc_ir.relationships}
    assert "caption_of" in rel_types
    assert "illustrates" in rel_types


def test_pptx_native_diagram_renders_via_libreoffice(tmp_path: Path) -> None:
    from pptx import Presentation
    from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
    from pptx.util import Inches

    from backend.app.document_intelligence.office_converter import find_libreoffice

    if not find_libreoffice():
        pytest.skip("LibreOffice not installed")

    pptx_path = tmp_path / "diagram_slide.pptx"
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    assert slide.shapes.title is not None
    slide.shapes.title.text = "Two-Phase Commit Flow"
    slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(1), Inches(2), Inches(2), Inches(1))
    slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(5), Inches(2), Inches(2), Inches(1))
    slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(3), Inches(2.5), Inches(5), Inches(2.5))
    slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(5), Inches(2.7), Inches(3), Inches(2.7))
    prs.save(str(pptx_path))

    out_dir = tmp_path / "lo_out"
    doc_ir, report = process_document(
        pptx_path,
        document_id="doc_pptx_diag",
        output_dir=out_dir,
        save_output=True,
    )

    assert report.is_valid
    assert any(w.code == "native_shape_diagram_detected" for w in doc_ir.pages[0].warnings)
    assert doc_ir.metadata["rendered_diagram_slides"] == 1
    assert any(a.source == "rendered_slide" and Path(a.local_path).exists() for a in doc_ir.assets)
    assert any(e.type == "diagram" for e in doc_ir.pages[0].elements)


def test_file_type_detection_rejects_unknown_extensions(tmp_path: Path) -> None:
    assert detect_file_type("notes.MARKDOWN") == "md"
    assert detect_file_type("scan.JPEG") == "jpg"
    assert detect_file_type("deck.PPT") == "ppt"
    assert detect_file_type("doc.DOCX") == "docx"

    unknown = tmp_path / "archive.xyz"
    unknown.write_text("x", encoding="utf-8")
    with pytest.raises(UnsupportedFileTypeError):
        process_document(unknown)
