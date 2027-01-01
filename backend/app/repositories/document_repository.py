"""Repository operations for workspace-scoped documents and exam paper groups."""

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.document import Document


def create_document_record(
    db: Session,
    *,
    document_id: str,
    workspace_id: str,
    owner_id: str,
    filename: str,
    file_type: str,
    mime_type: str,
    role: str,
    object_key: str,
    size_bytes: int,
    sha256: str | None = None,
    exam_year: int | None = None,
    exam_type: str | None = None,
    paper_group_id: str | None = None,
    page_order: int | None = None,
) -> Document:
    doc = Document(
        id=document_id,
        workspace_id=workspace_id,
        owner_id=owner_id,
        filename=filename,
        file_type=file_type,
        mime_type=mime_type,
        role=role,
        status="pending_upload",
        object_key=object_key,
        size_bytes=size_bytes,
        sha256=sha256.lower() if sha256 else None,
        exam_year=exam_year,
        exam_type=exam_type,
        paper_group_id=paper_group_id,
        page_order=page_order,
    )
    db.add(doc)
    db.flush()
    return doc


def get_document_by_id(db: Session, document_id: str) -> Document | None:
    return db.get(Document, document_id)


def find_duplicate_in_workspace(
    db: Session,
    *,
    workspace_id: str,
    sha256: str,
) -> Document | None:
    stmt = select(Document).where(
        Document.workspace_id == workspace_id,
        Document.sha256 == sha256.lower(),
        Document.status == "uploaded",
    )
    return db.scalar(stmt)


def list_workspace_documents(db: Session, workspace_id: str) -> list[Document]:
    stmt = (
        select(Document)
        .where(
            Document.workspace_id == workspace_id,
            Document.status != "deleted",
        )
        .order_by(Document.created_at.desc())
    )
    return list(db.scalars(stmt).all())


def list_paper_group_documents(
    db: Session,
    *,
    workspace_id: str,
    paper_group_id: str,
) -> list[Document]:
    stmt = (
        select(Document)
        .where(
            Document.workspace_id == workspace_id,
            Document.paper_group_id == paper_group_id,
            Document.status != "deleted",
        )
        .order_by(Document.page_order.asc().nullslast(), Document.created_at.asc())
    )
    return list(db.scalars(stmt).all())


def update_document_status(
    db: Session,
    doc: Document,
    *,
    status: str,
    size_bytes: int | None = None,
) -> Document:
    doc.status = status
    if size_bytes is not None:
        doc.size_bytes = size_bytes
    doc.updated_at = datetime.now(timezone.utc)
    db.flush()
    return doc
