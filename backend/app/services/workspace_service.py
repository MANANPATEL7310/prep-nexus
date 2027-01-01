"""Workspace ownership and lifecycle rules."""

from sqlalchemy.orm import Session

from backend.app.core.exceptions import ForbiddenError, NotFoundError
from backend.app.models.workspace import Workspace
from backend.app.repositories import workspace_repository as repo
from backend.app.schemas.workspace import WorkspaceCreate, WorkspaceUpdate


def get_owned_workspace(db: Session, *, workspace_id: str, owner_id: str) -> Workspace:
    """Return workspace only if it exists AND belongs to `owner_id`."""
    workspace = repo.get_workspace_by_id(db, workspace_id)
    if workspace is None:
        raise NotFoundError(f"Workspace '{workspace_id}' not found.")
    if workspace.owner_id != owner_id:
        raise ForbiddenError("You do not have access to this workspace.")
    return workspace


def list_my_workspaces(db: Session, *, owner_id: str) -> list[Workspace]:
    return repo.list_workspaces_for_owner(db, owner_id)


def create_my_workspace(
    db: Session,
    *,
    owner_id: str,
    payload: WorkspaceCreate,
) -> Workspace:
    return repo.create_workspace(db, owner_id=owner_id, payload=payload)


def update_my_workspace(
    db: Session,
    *,
    workspace_id: str,
    owner_id: str,
    payload: WorkspaceUpdate,
) -> Workspace:
    workspace = get_owned_workspace(db, workspace_id=workspace_id, owner_id=owner_id)
    return repo.update_workspace(db, workspace, payload)


def delete_my_workspace(
    db: Session,
    *,
    workspace_id: str,
    owner_id: str,
) -> None:
    workspace = get_owned_workspace(db, workspace_id=workspace_id, owner_id=owner_id)
    repo.delete_workspace(db, workspace)
