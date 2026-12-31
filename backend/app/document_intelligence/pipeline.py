"""Single-document Phase 2 pipeline: file -> normalized, validated Document IR."""

import hashlib
import tempfile
from pathlib import Path

from backend.app.document_intelligence.docx_parser import parse_docx_file
from backend.app.document_intelligence.normalize import normalize_document
from backend.app.document_intelligence.ocr import parse_image_file
from backend.app.document_intelligence.office_converter import convert_ppt_to_pptx
from backend.app.document_intelligence.pdf_parser import parse_pdf_file
from backend.app.document_intelligence.relationships import detect_relationships
from backend.app.document_intelligence.slides_parser import parse_pptx_file
from backend.app.document_intelligence.text_parser import parse_text_file
from backend.app.document_intelligence.validation import (
    ValidationReport,
    validate_document_ir,
)
from backend.app.schemas.document_ir import DocumentIR, DocumentRole
from backend.app.utils.file_types import choose_parser, detect_file_type

DEFAULT_OUTPUT_DIR = Path("local_data")


def compute_sha256(file_path: Path) -> str:
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def process_document(
    file_path: str | Path,
    *,
    role: DocumentRole = "faculty_material",
    document_id: str | None = None,
    output_dir: str | Path | None = None,
    save_output: bool = False,
) -> tuple[DocumentIR, ValidationReport]:
    """Convert one local file into validated Document IR without DB or AI calls."""
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"Input file not found: {path}")

    file_type = detect_file_type(path)
    parser_kind = choose_parser(file_type)
    sha256 = compute_sha256(path)
    doc_id = document_id or f"doc_{sha256[:12]}"
    base_out = Path(output_dir) if output_dir is not None else DEFAULT_OUTPUT_DIR

    if parser_kind == "text":
        raw_doc = parse_text_file(
            path,
            document_id=doc_id,
            file_type=file_type,
            role=role,
            sha256=sha256,
        )
    elif parser_kind == "pdf":
        raw_doc = parse_pdf_file(
            path,
            document_id=doc_id,
            role=role,
            sha256=sha256,
            output_dir=base_out,
            save_assets=save_output,
        )
    elif parser_kind == "pptx":
        raw_doc = parse_pptx_file(
            path,
            document_id=doc_id,
            role=role,
            sha256=sha256,
            output_dir=base_out,
            save_assets=save_output,
        )
    elif parser_kind == "ppt":
        with tempfile.TemporaryDirectory(prefix="prepnexus_ppt_") as tmp_dir:
            converted_pptx = convert_ppt_to_pptx(path, tmp_dir)
            raw_doc = parse_pptx_file(
                converted_pptx,
                document_id=doc_id,
                role=role,
                sha256=sha256,
                output_dir=base_out,
                save_assets=save_output,
                original_filename=path.name,
                file_type="ppt",
            )
    elif parser_kind == "docx":
        raw_doc = parse_docx_file(
            path,
            document_id=doc_id,
            role=role,
            sha256=sha256,
            output_dir=base_out,
            save_assets=save_output,
        )
    elif parser_kind == "image":
        raw_doc = parse_image_file(
            path,
            document_id=doc_id,
            file_type=file_type,
            role=role,
            sha256=sha256,
            output_dir=base_out,
            save_assets=save_output,
        )
    else:
        raise ValueError(f"Unsupported parser family '{parser_kind}'.")

    doc_ir = normalize_document(raw_doc)
    doc_ir = doc_ir.model_copy(update={"relationships": detect_relationships(doc_ir)})
    report = validate_document_ir(doc_ir)

    if save_output:
        ir_dir = base_out / "ir"
        ir_dir.mkdir(parents=True, exist_ok=True)
        out_path = ir_dir / f"{doc_ir.document_id}.json"
        out_path.write_text(doc_ir.model_dump_json(indent=2), encoding="utf-8")

    return doc_ir, report
