"""Document upload lifecycle, ownership checks, deduplication, and paper ordering."""

from uuid import uuid4

from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.exceptions import (
    AppError,
    BadRequestError,
    ForbiddenError,
    NotFoundError,
)
from backend.app.models.document import Document
from backend.app.providers.storage.r2_client import ObjectStorageClient
from backend.app.repositories import document_repository as doc_repo
from backend.app.repositories import job_repository as job_repo
from backend.app.schemas.document import (
    DownloadUrlResponse,
    ReorderPaperPagesRequest,
    UploadUrlRequest,
    UploadUrlResponse,
)
from backend.app.services import storage_service, usage_service, workspace_service
from backend.app.utils.file_types import UnsupportedFileTypeError, detect_file_type
from backend.app.utils.hashing import is_valid_sha256


class DuplicateDocumentError(AppError):
    status_code = 409
    error_code = "duplicate_document"


def get_owned_document(db: Session, *, document_id: str, owner_id: str) -> Document:
    doc = doc_repo.get_document_by_id(db, document_id)
    if doc is None or doc.status == "deleted":
        raise NotFoundError(f"Document '{document_id}' not found.")
    if doc.owner_id != owner_id:
        raise ForbiddenError("You do not have access to this document.")
    return doc


def initiate_upload(
    db: Session,
    storage: ObjectStorageClient,
    *,
    workspace_id: str,
    owner_id: str,
    payload: UploadUrlRequest,
) -> UploadUrlResponse:
    settings = get_settings()
    workspace_service.get_owned_workspace(db, workspace_id=workspace_id, owner_id=owner_id)

    try:
        file_type = detect_file_type(payload.filename)
    except UnsupportedFileTypeError as exc:
        raise BadRequestError(str(exc), error_code="unsupported_file_type") from exc

    if payload.size_bytes > settings.max_upload_file_bytes:
        max_mb = settings.max_upload_file_bytes // (1024 * 1024)
        raise BadRequestError(
            f"File exceeds maximum allowed size of {max_mb} MB.",
            error_code="file_too_large",
        )

    if payload.sha256 is not None:
        if not is_valid_sha256(payload.sha256):
            raise BadRequestError("sha256 must be a 64-character hex digest.")
        existing = doc_repo.find_duplicate_in_workspace(
            db, workspace_id=workspace_id, sha256=payload.sha256
        )
        if existing is not None:
            raise DuplicateDocumentError(
                f"Identical file already uploaded as '{existing.filename}' (id={existing.id})."
            )

    document_id = str(uuid4())
    object_key = storage_service.build_object_key(workspace_id, document_id, payload.filename)
    safe_filename = storage_service.sanitize_filename(payload.filename)

    doc_repo.create_document_record(
        db,
        document_id=document_id,
        workspace_id=workspace_id,
        owner_id=owner_id,
        filename=safe_filename,
        file_type=file_type,
        mime_type=payload.mime_type,
        role=payload.role,
        object_key=object_key,
        size_bytes=payload.size_bytes,
        sha256=payload.sha256,
        exam_year=payload.exam_year,
        exam_type=payload.exam_type,
        paper_group_id=payload.paper_group_id,
        page_order=payload.page_order,
    )

    try:
        warning_active, projected_bytes, limit_bytes = usage_service.reserve_upload_bytes(
            db,
            document_id=document_id,
            workspace_id=workspace_id,
            owner_id=owner_id,
            size_bytes=payload.size_bytes,
        )
        upload_url = storage.generate_upload_url(
            object_key,
            content_type=payload.mime_type,
            expires_in=settings.r2_presign_ttl_seconds,
        )
    except Exception:
        db.rollback()
        raise

    db.commit()
    return UploadUrlResponse(
        document_id=document_id,
        object_key=object_key,
        upload_url=upload_url,
        expires_in_seconds=settings.r2_presign_ttl_seconds,
        reserved_bytes=payload.size_bytes,
        storage_warning=warning_active,
        usage_bytes=projected_bytes,
        limit_bytes=limit_bytes,
    )


def confirm_upload(
    db: Session,
    storage: ObjectStorageClient,
    *,
    document_id: str,
    owner_id: str,
) -> Document:
    settings = get_settings()
    doc = get_owned_document(db, document_id=document_id, owner_id=owner_id)
    if doc.status == "uploaded":
        return doc

    obj = storage_service.verify_uploaded_object(storage, doc.object_key)
    if obj is None:
        usage_service.release_upload(db, document_id=doc.id)
        doc_repo.update_document_status(db, doc, status="failed")
        db.commit()
        raise BadRequestError(
            "Uploaded object was not found in storage. Reservation has been released.",
            error_code="upload_object_missing",
        )

    if obj.size_bytes > settings.max_upload_file_bytes:
        storage_service.delete_stored_object(storage, doc.object_key)
        usage_service.release_upload(db, document_id=doc.id)
        doc_repo.update_document_status(db, doc, status="failed")
        db.commit()
        raise BadRequestError(
            "Uploaded file exceeded maximum allowed size and was deleted.",
            error_code="file_too_large",
        )

    try:
        usage_service.reconcile_upload(db, document_id=doc.id, actual_bytes=obj.size_bytes)
    except Exception:
        storage_service.delete_stored_object(storage, doc.object_key)
        doc_repo.update_document_status(db, doc, status="failed")
        db.commit()
        raise

    doc_repo.update_document_status(db, doc, status="uploaded", size_bytes=obj.size_bytes)
    # Auto-queue ingestion job atomically while preventing duplicate active jobs.
    existing_job = job_repo.get_active_job_for_document(
        db, document_id=doc.id, job_type="ingestion"
    )
    if existing_job is None:
        job_repo.create_job(
            db,
            workspace_id=doc.workspace_id,
            owner_id=owner_id,
            document_id=doc.id,
            job_type="ingestion",
            run_vision=settings.ingestion_run_vision,
            max_attempts=settings.ingestion_max_attempts,
            checkpoint_json={"completed_stages": []},
        )
    db.commit()
    db.refresh(doc)
    return doc


def list_documents(db: Session, *, workspace_id: str, owner_id: str) -> list[Document]:
    workspace_service.get_owned_workspace(db, workspace_id=workspace_id, owner_id=owner_id)
    return doc_repo.list_workspace_documents(db, workspace_id)


def get_download_url(
    db: Session,
    storage: ObjectStorageClient,
    *,
    document_id: str,
    owner_id: str,
) -> DownloadUrlResponse:
    settings = get_settings()
    doc = get_owned_document(db, document_id=document_id, owner_id=owner_id)
    if doc.status != "uploaded":
        raise BadRequestError("Document is not available for download yet.")
    url = storage.generate_download_url(
        doc.object_key,
        filename=doc.filename,
        expires_in=settings.r2_presign_ttl_seconds,
    )
    return DownloadUrlResponse(
        document_id=doc.id,
        filename=doc.filename,
        download_url=url,
        expires_in_seconds=settings.r2_presign_ttl_seconds,
    )


def reorder_paper_pages(
    db: Session,
    *,
    workspace_id: str,
    owner_id: str,
    payload: ReorderPaperPagesRequest,
) -> list[Document]:
    workspace_service.get_owned_workspace(db, workspace_id=workspace_id, owner_id=owner_id)
    unique_ids = list(dict.fromkeys(payload.ordered_document_ids))
    if len(unique_ids) != len(payload.ordered_document_ids):
        raise BadRequestError("ordered_document_ids contains duplicate IDs.")

    updated: list[Document] = []
    for order_idx, doc_id in enumerate(unique_ids, start=1):
        doc = get_owned_document(db, document_id=doc_id, owner_id=owner_id)
        if doc.workspace_id != workspace_id:
            raise ForbiddenError("All ordered pages must belong to the same workspace.")
        doc.paper_group_id = payload.paper_group_id
        doc.page_order = order_idx
        updated.append(doc)

    db.commit()
    for doc in updated:
        db.refresh(doc)
    return updated


def delete_document(
    db: Session,
    storage: ObjectStorageClient,
    *,
    document_id: str,
    owner_id: str,
) -> None:
    doc = get_owned_document(db, document_id=document_id, owner_id=owner_id)
    storage_service.delete_stored_object(storage, doc.object_key)
    usage_service.release_upload(db, document_id=doc.id)
    doc_repo.update_document_status(db, doc, status="deleted")
    db.commit()
