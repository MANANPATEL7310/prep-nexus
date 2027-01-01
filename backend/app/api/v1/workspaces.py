"""Owner-scoped subject workspace CRUD routes."""

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from backend.app.core.security import get_current_profile
from backend.app.database.session import get_db
from backend.app.models.workspace import Profile, Workspace
from backend.app.schemas.workspace import WorkspaceCreate, WorkspaceOut, WorkspaceUpdate
from backend.app.services import workspace_service as service

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


@router.get("", response_model=list[WorkspaceOut])
def list_workspaces(
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> list[Workspace]:
    return service.list_my_workspaces(db, owner_id=profile.id)


@router.post("", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
def create_workspace(
    payload: WorkspaceCreate,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> Workspace:
    return service.create_my_workspace(db, owner_id=profile.id, payload=payload)


@router.get("/{workspace_id}", response_model=WorkspaceOut)
def get_workspace(
    workspace_id: str,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> Workspace:
    return service.get_owned_workspace(db, workspace_id=workspace_id, owner_id=profile.id)


@router.patch("/{workspace_id}", response_model=WorkspaceOut)
def update_workspace(
    workspace_id: str,
    payload: WorkspaceUpdate,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> Workspace:
    return service.update_my_workspace(
        db,
        workspace_id=workspace_id,
        owner_id=profile.id,
        payload=payload,
    )


@router.delete("/{workspace_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workspace(
    workspace_id: str,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> Response:
    service.delete_my_workspace(db, workspace_id=workspace_id, owner_id=profile.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
