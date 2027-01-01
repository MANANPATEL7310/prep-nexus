"""Private document upload, confirmation, listing, exam-page ordering, download, and deletion routes."""

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from backend.app.core.security import get_current_profile
from backend.app.database.session import get_db
from backend.app.models.document import Document
from backend.app.models.workspace import Profile
from backend.app.providers.storage.r2_client import ObjectStorageClient, get_r2_client
from backend.app.schemas.document import (
    DocumentOut,
    DownloadUrlResponse,
    ReorderPaperPagesRequest,
    StorageUsageOut,
    UploadUrlRequest,
    UploadUrlResponse,
)
from backend.app.services import document_service as service
from backend.app.services import usage_service

router = APIRouter(tags=["documents"])


@router.get("/storage/usage", response_model=StorageUsageOut)
def get_storage_usage(
    _profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> StorageUsageOut:
    """Return current global R2 usage vs warning (8 GB) and block (9 GB) limits."""
    return usage_service.get_storage_usage(db)


@router.post(
    "/workspaces/{workspace_id}/documents/upload-url",
    response_model=UploadUrlResponse,
    status_code=status.HTTP_201_CREATED,
)
def request_upload_url(
    workspace_id: str,
    payload: UploadUrlRequest,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
    storage: ObjectStorageClient = Depends(get_r2_client),
) -> UploadUrlResponse:
    return service.initiate_upload(
        db,
        storage,
        workspace_id=workspace_id,
        owner_id=profile.id,
        payload=payload,
    )


@router.get("/workspaces/{workspace_id}/documents", response_model=list[DocumentOut])
def list_workspace_documents(
    workspace_id: str,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> list[Document]:
    return service.list_documents(db, workspace_id=workspace_id, owner_id=profile.id)


@router.post(
    "/workspaces/{workspace_id}/documents/reorder-paper",
    response_model=list[DocumentOut],
)
def reorder_paper_pages(
    workspace_id: str,
    payload: ReorderPaperPagesRequest,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> list[Document]:
    return service.reorder_paper_pages(
        db,
        workspace_id=workspace_id,
        owner_id=profile.id,
        payload=payload,
    )


@router.post("/documents/{document_id}/confirm", response_model=DocumentOut)
def confirm_upload(
    document_id: str,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
    storage: ObjectStorageClient = Depends(get_r2_client),
) -> Document:
    return service.confirm_upload(
        db,
        storage,
        document_id=document_id,
        owner_id=profile.id,
    )


@router.get("/documents/{document_id}/download-url", response_model=DownloadUrlResponse)
def get_download_url(
    document_id: str,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
    storage: ObjectStorageClient = Depends(get_r2_client),
) -> DownloadUrlResponse:
    return service.get_download_url(
        db,
        storage,
        document_id=document_id,
        owner_id=profile.id,
    )


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: str,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
    storage: ObjectStorageClient = Depends(get_r2_client),
) -> Response:
    service.delete_document(
        db,
        storage,
        document_id=document_id,
        owner_id=profile.id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
