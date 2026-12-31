"""Parse one local document into Document IR JSON for manual inspection.

Usage (from PrepNexus root):
    python3 -m backend.scripts.inspect_document path/to/notes.md
    python3 -m backend.scripts.inspect_document path/to/notes.txt --role syllabus --output-dir local_data
"""

import argparse
import sys
from collections import Counter
from pathlib import Path

from backend.app.document_intelligence.pipeline import DEFAULT_OUTPUT_DIR, process_document


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect Document IR for one local file.")
    parser.add_argument("file_path", help="Path to a local document file.")
    parser.add_argument(
        "--role",
        choices=("faculty_material", "past_paper", "syllabus"),
        default="faculty_material",
        help="Logical document role.",
    )
    parser.add_argument(
        "--document-id",
        default=None,
        help="Optional explicit document_id (defaults to sha256 prefix).",
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Base output directory for IR JSON and extracted assets (default: local_data).",
    )
    args = parser.parse_args()

    try:
        doc_ir, report = process_document(
            args.file_path,
            role=args.role,
            document_id=args.document_id,
            output_dir=args.output_dir,
            save_output=True,
        )
    except (FileNotFoundError, ValueError, NotImplementedError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    counts = Counter(el.type for page in doc_ir.pages for el in page.elements)
    out_path = Path(args.output_dir) / "ir" / f"{doc_ir.document_id}.json"

    print(f"Document ID : {doc_ir.document_id}")
    print(f"File        : {doc_ir.filename} ({doc_ir.file_type}, role={doc_ir.role})")
    print(f"Pages       : {doc_ir.page_count}")
    print(f"Elements    : {dict(sorted(counts.items()))}")
    print(f"Assets      : {len(doc_ir.assets)}")
    print(f"Links       : {len(doc_ir.relationships)}")
    print(f"Valid       : {report.is_valid}")
    print(f"Saved JSON  : {out_path}")

    all_warnings = list(doc_ir.warnings) + list(report.warnings)
    if all_warnings:
        print("Warnings:")
        for w in all_warnings:
            print(f"  - [{w.code}] {w.message}")
    if report.errors:
        print("Errors:")
        for e in report.errors:
            print(f"  - [{e.code}] {e.message}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
