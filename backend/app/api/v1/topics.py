"""Owner-isolated topic hierarchy, coverage analysis, and knowledge build endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.core.security import get_current_profile
from backend.app.database.session import get_db
from backend.app.models.workspace import Profile
from backend.app.pipelines.knowledge_pipeline import (
    build_workspace_knowledge,
    get_workspace_topic_tree,
)
from backend.app.schemas.topic import (
    KnowledgeBuildRequest,
    KnowledgeBuildResponse,
    TopicListResponse,
)
from backend.app.services import workspace_service

router = APIRouter(tags=["topics"])


@router.get("/workspaces/{workspace_id}/topics", response_model=TopicListResponse)
def list_topics(
    workspace_id: str,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> TopicListResponse:
    workspace_service.get_owned_workspace(db, workspace_id=workspace_id, owner_id=profile.id)
    return get_workspace_topic_tree(db, workspace_id=workspace_id)


@router.post("/workspaces/{workspace_id}/knowledge/build", response_model=KnowledgeBuildResponse)
def build_knowledge(
    workspace_id: str,
    payload: KnowledgeBuildRequest | None = None,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> KnowledgeBuildResponse:
    workspace_service.get_owned_workspace(db, workspace_id=workspace_id, owner_id=profile.id)
    req = payload or KnowledgeBuildRequest()
    return build_workspace_knowledge(
        db,
        workspace_id=workspace_id,
        owner_id=profile.id,
        use_llm=req.use_llm,
        min_covered_words=req.min_covered_words,
        run_indexing=req.run_indexing,
    )
