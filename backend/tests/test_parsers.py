"""Unit tests for Phase 2 parsers, normalization, and single-document pipeline."""

import json
from pathlib import Path

import pytest

from backend.app.document_intelligence.pipeline import process_document
from backend.app.utils.file_types import UnsupportedFileTypeError, detect_file_type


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


def test_file_type_detection_and_future_parser_guard(tmp_path: Path) -> None:
    assert detect_file_type("notes.MARKDOWN") == "md"
    assert detect_file_type("scan.JPEG") == "jpg"

    unknown = tmp_path / "archive.xyz"
    unknown.write_text("x", encoding="utf-8")
    with pytest.raises(UnsupportedFileTypeError):
        process_document(unknown)

    pdf_stub = tmp_path / "sample.pdf"
    pdf_stub.write_bytes(b"%PDF-1.4")
    with pytest.raises(NotImplementedError, match="Step 2.3"):
        process_document(pdf_stub)
