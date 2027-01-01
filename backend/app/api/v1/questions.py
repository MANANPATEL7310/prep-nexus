"""Owner-isolated important questions and past-paper analysis endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.core.security import get_current_profile
from backend.app.database.session import get_db
from backend.app.models.workspace import Profile
from backend.app.pipelines.exam_pipeline import (
    get_workspace_questions_response,
    run_exam_analysis,
)
from backend.app.schemas.question import ExamAnalysisRequest, QuestionListResponse
from backend.app.services import workspace_service

router = APIRouter(tags=["questions"])


@router.get("/workspaces/{workspace_id}/questions", response_model=QuestionListResponse)
def list_questions(
    workspace_id: str,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> QuestionListResponse:
    workspace_service.get_owned_workspace(db, workspace_id=workspace_id, owner_id=profile.id)
    return get_workspace_questions_response(db, workspace_id=workspace_id)


@router.post("/workspaces/{workspace_id}/questions/analyze", response_model=QuestionListResponse)
def analyze_questions(
    workspace_id: str,
    payload: ExamAnalysisRequest | None = None,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> QuestionListResponse:
    workspace_service.get_owned_workspace(db, workspace_id=workspace_id, owner_id=profile.id)
    req = payload or ExamAnalysisRequest()
    return run_exam_analysis(
        db,
        workspace_id=workspace_id,
        owner_id=profile.id,
        use_llm=req.use_llm,
        max_practice_questions=req.max_practice_questions,
    )
