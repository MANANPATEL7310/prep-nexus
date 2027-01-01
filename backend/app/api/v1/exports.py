"""Private R2 export and authorized presigned download routes for guides and important questions."""

from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.exceptions import BadRequestError, NotFoundError
from backend.app.core.security import get_current_profile
from backend.app.database.session import get_db
from backend.app.models.document import Document
from backend.app.models.workspace import Profile
from backend.app.providers.storage.r2_client import ObjectStorageClient, get_r2_client
from backend.app.rendering.docx_renderer import render_docx_bytes
from backend.app.rendering.document_assembler import (
    assemble_important_questions,
    assemble_study_guide,
)
from backend.app.rendering.pdf_renderer import render_pdf_bytes
from backend.app.repositories import question_repository as q_repo
from backend.app.services import generation_service, workspace_service
from backend.app.exam_analysis.paper_parser import group_past_papers

router = APIRouter(tags=["exports"])

ExportFormat = Literal["pdf", "docx", "both"]
_MIME_BY_FMT = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


class ExportItemOut(BaseModel):
    format: str
    object_key: str
    size_bytes: int
    download_url: str
    expires_in_seconds: int


class ExportBundleResponse(BaseModel):
    workspace_id: str
    guide_id: str | None = None
    exports: list[ExportItemOut] = Field(default_factory=list)


def _selected_formats(fmt: ExportFormat) -> list[str]:
    return ["pdf", "docx"] if fmt == "both" else [fmt]


def _upload_and_presign(
    storage: ObjectStorageClient,
    *,
    object_key: str,
    fmt: str,
    data: bytes,
    filename: str,
    ttl: int,
) -> ExportItemOut:
    storage.put_object_bytes(object_key, data, content_type=_MIME_BY_FMT[fmt])
    url = storage.generate_download_url(object_key, filename=filename, expires_in=ttl)
    return ExportItemOut(
        format=fmt,
        object_key=object_key,
        size_bytes=len(data),
        download_url=url,
        expires_in_seconds=ttl,
    )


@router.post("/guides/{guide_id}/export", response_model=ExportBundleResponse)
def export_study_guide(
    guide_id: str,
    format: ExportFormat = Query(default="both"),
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
    storage: ObjectStorageClient = Depends(get_r2_client),
) -> ExportBundleResponse:
    """Render a saved StudyGuide to PDF and/or DOCX and store privately in Cloudflare R2."""
    settings = get_settings()
    guide, sections = generation_service.get_owned_guide_with_sections(
        db, guide_id=guide_id, owner_id=profile.id
    )
    if not sections:
        raise BadRequestError("Study guide has no generated sections to export.")
    ws = workspace_service.get_owned_workspace(
        db, workspace_id=guide.workspace_id, owner_id=profile.id
    )
    assembled = assemble_study_guide(
        guide,
        sections,
        subject_name=ws.subject_name,
        storage=storage,
    )

    export_keys = dict(guide.export_keys_json or {})
    items: list[ExportItemOut] = []
    safe_slug = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in guide.title[:48]).strip("_") or "study_guide"

    for fmt in _selected_formats(format):
        data = render_pdf_bytes(assembled) if fmt == "pdf" else render_docx_bytes(assembled)
        key = f"workspaces/{guide.workspace_id}/guides/{guide.id}/guide_v{guide.version}.{fmt}"
        fname = f"{safe_slug}_v{guide.version}.{fmt}"
        items.append(
            _upload_and_presign(
                storage,
                object_key=key,
                fmt=fmt,
                data=data,
                filename=fname,
                ttl=settings.r2_presign_ttl_seconds,
            )
        )
        export_keys[fmt] = key

    guide.export_keys_json = export_keys
    db.commit()
    return ExportBundleResponse(workspace_id=guide.workspace_id, guide_id=guide.id, exports=items)


@router.get("/guides/{guide_id}/exports/{fmt}/download-url", response_model=ExportItemOut)
def get_guide_export_download_url(
    guide_id: str,
    fmt: Literal["pdf", "docx"],
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
    storage: ObjectStorageClient = Depends(get_r2_client),
) -> ExportItemOut:
    """Return an authorized presigned download link for a previously exported guide file."""
    settings = get_settings()
    guide, _sections = generation_service.get_owned_guide_with_sections(
        db, guide_id=guide_id, owner_id=profile.id
    )
    key = (guide.export_keys_json or {}).get(fmt)
    if not key:
        raise NotFoundError(f"No '{fmt}' export found for guide '{guide_id}'. Run POST /export first.")
    meta = storage.head_object(key)
    size_bytes = meta.size_bytes if meta is not None else 0
    url = storage.generate_download_url(
        key,
        filename=f"study_guide_v{guide.version}.{fmt}",
        expires_in=settings.r2_presign_ttl_seconds,
    )
    return ExportItemOut(
        format=fmt,
        object_key=key,
        size_bytes=size_bytes,
        download_url=url,
        expires_in_seconds=settings.r2_presign_ttl_seconds,
    )


@router.post("/workspaces/{workspace_id}/questions/export", response_model=ExportBundleResponse)
def export_important_questions(
    workspace_id: str,
    format: ExportFormat = Query(default="both"),
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
    storage: ObjectStorageClient = Depends(get_r2_client),
) -> ExportBundleResponse:
    """Export ranked historical & labeled practice questions to private R2 as PDF and/or DOCX."""
    settings = get_settings()
    ws = workspace_service.get_owned_workspace(
        db, workspace_id=workspace_id, owner_id=profile.id
    )
    _paper_rows, imp_rows = q_repo.list_workspace_questions(db, workspace_id=workspace_id)
    if not imp_rows:
        raise BadRequestError("No ranked questions found. Run POST /questions/analyze first.")

    docs = list(
        db.execute(
            select(Document).where(
                Document.workspace_id == workspace_id,
                Document.status != "deleted",
            )
        )
        .scalars()
        .all()
    )
    distinct_count = len(group_past_papers(docs))
    assembled = assemble_important_questions(
        imp_rows,
        subject_name=ws.subject_name,
        distinct_paper_count=distinct_count,
    )

    items: list[ExportItemOut] = []
    for fmt in _selected_formats(format):
        data = render_pdf_bytes(assembled) if fmt == "pdf" else render_docx_bytes(assembled)
        key = f"workspaces/{workspace_id}/exports/important_questions.{fmt}"
        items.append(
            _upload_and_presign(
                storage,
                object_key=key,
                fmt=fmt,
                data=data,
                filename=f"{ws.subject_name.replace(' ', '_')}_important_questions.{fmt}",
                ttl=settings.r2_presign_ttl_seconds,
            )
        )
    return ExportBundleResponse(workspace_id=workspace_id, guide_id=None, exports=items)
