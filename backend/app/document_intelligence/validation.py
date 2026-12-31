"""Cross-document integrity checks for Document IR v1.0."""

from dataclasses import dataclass, field

from backend.app.schemas.document_ir import DocumentIR, DocumentWarning

LOW_OCR_CONFIDENCE_THRESHOLD = 0.60


@dataclass
class ValidationReport:
    """Result of validating a DocumentIR instance for structural integrity."""

    errors: list[DocumentWarning] = field(default_factory=list)
    warnings: list[DocumentWarning] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return len(self.errors) == 0


def validate_document_ir(doc: DocumentIR) -> ValidationReport:
    """Check IDs, page ordering, element ordering, references, and readability."""
    report = ValidationReport()

    if doc.page_count != len(doc.pages):
        report.errors.append(
            DocumentWarning(
                code="page_count_mismatch",
                message=(
                    f"page_count ({doc.page_count}) does not match "
                    f"number of pages ({len(doc.pages)})."
                ),
                severity="error",
            )
        )

    if not doc.pages:
        report.warnings.append(
            DocumentWarning(
                code="empty_document",
                message="Document contains zero pages.",
                severity="warning",
            )
        )

    seen_pages: set[int] = set()
    prev_page_number = 0
    element_ids: set[str] = set()
    parent_refs: list[tuple[str, str, int]] = []
    asset_refs: list[tuple[str, str, int]] = []
    referenced_assets: set[str] = set()
    asset_ids: set[str] = set()

    for asset in doc.assets:
        if asset.asset_id in asset_ids:
            report.errors.append(
                DocumentWarning(
                    code="duplicate_asset_id",
                    message=f"Duplicate asset_id '{asset.asset_id}'.",
                    severity="error",
                    page_number=asset.page_number,
                )
            )
        asset_ids.add(asset.asset_id)

    for page in doc.pages:
        pnum = page.page_number
        if pnum in seen_pages:
            report.errors.append(
                DocumentWarning(
                    code="duplicate_page_number",
                    message=f"Duplicate page_number {pnum}.",
                    severity="error",
                    page_number=pnum,
                )
            )
        elif pnum <= prev_page_number:
            report.errors.append(
                DocumentWarning(
                    code="page_order_invalid",
                    message=(
                        f"Page {pnum} appears after page {prev_page_number}; "
                        "pages must be strictly ascending."
                    ),
                    severity="error",
                    page_number=pnum,
                )
            )
        seen_pages.add(pnum)
        prev_page_number = pnum

        if not page.elements:
            report.warnings.append(
                DocumentWarning(
                    code="empty_page",
                    message=f"Page {pnum} contains no extracted elements.",
                    severity="warning",
                    page_number=pnum,
                )
            )

        prev_order = 0
        ocr_confidences: list[float] = []
        has_text_on_page = False

        for el in page.elements:
            if el.id in element_ids:
                report.errors.append(
                    DocumentWarning(
                        code="duplicate_element_id",
                        message=f"Duplicate element id '{el.id}'.",
                        severity="error",
                        page_number=pnum,
                        element_id=el.id,
                    )
                )
            element_ids.add(el.id)

            if el.page_number != pnum:
                report.errors.append(
                    DocumentWarning(
                        code="element_page_mismatch",
                        message=(
                            f"Element '{el.id}' has page_number={el.page_number} "
                            f"inside page {pnum}."
                        ),
                        severity="error",
                        page_number=pnum,
                        element_id=el.id,
                    )
                )

            if el.order <= prev_order:
                report.errors.append(
                    DocumentWarning(
                        code="element_order_invalid",
                        message=(
                            f"Element '{el.id}' order ({el.order}) must be > "
                            f"previous order ({prev_order}) on page {pnum}."
                        ),
                        severity="error",
                        page_number=pnum,
                        element_id=el.id,
                    )
                )
            prev_order = el.order

            if el.parent_id is not None:
                parent_refs.append((el.id, el.parent_id, pnum))

            if el.type in ("image", "diagram"):
                if not el.asset_id:
                    report.errors.append(
                        DocumentWarning(
                            code="missing_asset_ref",
                            message=(
                                f"Visual element '{el.id}' ({el.type}) is missing asset_id."
                            ),
                            severity="error",
                            page_number=pnum,
                            element_id=el.id,
                        )
                    )
                else:
                    asset_refs.append((el.id, el.asset_id, pnum))
                    referenced_assets.add(el.asset_id)
            elif el.asset_id is not None:
                asset_refs.append((el.id, el.asset_id, pnum))
                referenced_assets.add(el.asset_id)

            if el.type == "table" and el.table is None and not (el.text and el.text.strip()):
                report.warnings.append(
                    DocumentWarning(
                        code="empty_table_data",
                        message=f"Table element '{el.id}' has neither table data nor text.",
                        severity="warning",
                        page_number=pnum,
                        element_id=el.id,
                    )
                )

            if el.text and el.text.strip():
                has_text_on_page = True
            if el.extraction_method == "ocr_tesseract" and el.confidence is not None:
                ocr_confidences.append(el.confidence)

        if page.is_scanned and not has_text_on_page:
            report.warnings.append(
                DocumentWarning(
                    code="unreadable_page",
                    message=f"Scanned page {pnum} produced no readable text.",
                    severity="warning",
                    page_number=pnum,
                )
            )
        elif ocr_confidences:
            avg_conf = sum(ocr_confidences) / len(ocr_confidences)
            if avg_conf < LOW_OCR_CONFIDENCE_THRESHOLD:
                report.warnings.append(
                    DocumentWarning(
                        code="low_ocr_confidence",
                        message=(
                            f"Page {pnum} has low average OCR confidence ({avg_conf:.2f})."
                        ),
                        severity="warning",
                        page_number=pnum,
                    )
                )

    for el_id, parent_id, pnum in parent_refs:
        if parent_id == el_id:
            report.errors.append(
                DocumentWarning(
                    code="self_parent_ref",
                    message=f"Element '{el_id}' cannot be its own parent.",
                    severity="error",
                    page_number=pnum,
                    element_id=el_id,
                )
            )
        elif parent_id not in element_ids:
            report.errors.append(
                DocumentWarning(
                    code="dangling_parent_ref",
                    message=f"Element '{el_id}' references missing parent_id '{parent_id}'.",
                    severity="error",
                    page_number=pnum,
                    element_id=el_id,
                )
            )

    for el_id, aid, pnum in asset_refs:
        if aid not in asset_ids:
            report.errors.append(
                DocumentWarning(
                    code="dangling_asset_ref",
                    message=f"Element '{el_id}' references missing asset_id '{aid}'.",
                    severity="error",
                    page_number=pnum,
                    element_id=el_id,
                )
            )

    for aid in sorted(asset_ids - referenced_assets):
        report.warnings.append(
            DocumentWarning(
                code="orphan_asset",
                message=f"Asset '{aid}' is not referenced by any element.",
                severity="warning",
            )
        )

    for rel in doc.relationships:
        if rel.source_id == rel.target_id:
            report.errors.append(
                DocumentWarning(
                    code="self_relationship",
                    message=f"Relationship '{rel.type}' cannot link '{rel.source_id}' to itself.",
                    severity="error",
                    element_id=rel.source_id,
                )
            )
        if rel.source_id not in element_ids:
            report.errors.append(
                DocumentWarning(
                    code="dangling_relationship_source",
                    message=(
                        f"Relationship '{rel.type}' source_id '{rel.source_id}' does not exist."
                    ),
                    severity="error",
                    element_id=rel.source_id,
                )
            )
        if rel.target_id not in element_ids:
            report.errors.append(
                DocumentWarning(
                    code="dangling_relationship_target",
                    message=(
                        f"Relationship '{rel.type}' target_id '{rel.target_id}' does not exist."
                    ),
                    severity="error",
                    element_id=rel.target_id,
                )
            )

    return report
