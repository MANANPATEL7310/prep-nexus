"""Authentication routes returning the verified, synced student profile."""

from fastapi import APIRouter, Depends

from backend.app.core.security import get_current_profile
from backend.app.models.workspace import Profile
from backend.app.schemas.workspace import ProfileOut

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/me", response_model=ProfileOut)
def get_me(profile: Profile = Depends(get_current_profile)) -> Profile:
    """Return the current student profile (auto-synced from Google OAuth / Supabase JWT)."""
    return profile
