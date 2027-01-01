"""Repository operations for student profiles and owner-scoped workspaces."""

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.workspace import Profile, Workspace
from backend.app.schemas.workspace import WorkspaceCreate, WorkspaceUpdate


def upsert_profile(
    db: Session,
    *,
    user_id: str,
    email: str | None = None,
    display_name: str | None = None,
    avatar_url: str | None = None,
    auth_provider: str = "google",
) -> Profile:
    """Create or update a student profile from verified JWT claims."""
    profile = db.get(Profile, user_id)
    now = datetime.now(timezone.utc)
    if profile is None:
        profile = Profile(
            id=user_id,
            email=email,
            display_name=display_name,
            avatar_url=avatar_url,
            auth_provider=auth_provider,
            created_at=now,
            updated_at=now,
        )
        db.add(profile)
    else:
        changed = False
        if email is not None and profile.email != email:
            profile.email = email
            changed = True
        if display_name is not None and profile.display_name != display_name:
            profile.display_name = display_name
            changed = True
        if avatar_url is not None and profile.avatar_url != avatar_url:
            profile.avatar_url = avatar_url
            changed = True
        if auth_provider and profile.auth_provider != auth_provider:
            profile.auth_provider = auth_provider
            changed = True
        if changed:
            profile.updated_at = now
    db.commit()
    db.refresh(profile)
    return profile


def list_workspaces_for_owner(db: Session, owner_id: str) -> list[Workspace]:
    """List only workspaces owned by `owner_id`, newest first."""
    stmt = (
        select(Workspace)
        .where(Workspace.owner_id == owner_id)
        .order_by(Workspace.created_at.desc())
    )
    return list(db.scalars(stmt).all())


def get_workspace_by_id(db: Session, workspace_id: str) -> Workspace | None:
    return db.get(Workspace, workspace_id)


def create_workspace(
    db: Session,
    *,
    owner_id: str,
    payload: WorkspaceCreate,
) -> Workspace:
    workspace = Workspace(
        owner_id=owner_id,
        subject_name=payload.subject_name.strip(),
        university_name=payload.university_name.strip() if payload.university_name else None,
        semester=payload.semester.strip() if payload.semester else None,
        exam_type=payload.exam_type.strip() if payload.exam_type else None,
        preferences=dict(payload.preferences),
    )
    db.add(workspace)
    db.commit()
    db.refresh(workspace)
    return workspace


def update_workspace(
    db: Session,
    workspace: Workspace,
    payload: WorkspaceUpdate,
) -> Workspace:
    if payload.subject_name is not None:
        workspace.subject_name = payload.subject_name.strip()
    if payload.university_name is not None:
        workspace.university_name = payload.university_name.strip() or None
    if payload.semester is not None:
        workspace.semester = payload.semester.strip() or None
    if payload.exam_type is not None:
        workspace.exam_type = payload.exam_type.strip() or None
    if payload.preferences is not None:
        workspace.preferences = dict(payload.preferences)
    workspace.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(workspace)
    return workspace


def delete_workspace(db: Session, workspace: Workspace) -> None:
    db.delete(workspace)
    db.commit()
