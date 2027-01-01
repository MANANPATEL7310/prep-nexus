"""Supabase Auth JWT verification (JWKS / ES256 & RS256) and profile sync."""

import time
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.exceptions import ServiceUnavailableError, UnauthorizedError
from backend.app.core.logging import get_logger
from backend.app.database.session import get_db
from backend.app.models.workspace import Profile
from backend.app.repositories.workspace_repository import upsert_profile

logger = get_logger(__name__)

_bearer_scheme = HTTPBearer(auto_error=False)
_ALLOWED_ALGORITHMS = ("ES256", "RS256")
_jwks_cache: dict[str, Any] = {"keys": None, "fetched_at": 0.0, "url": ""}


@dataclass(frozen=True)
class AuthenticatedUser:
    """Verified identity extracted from a Supabase Auth JWT."""

    user_id: str
    email: str | None = None
    display_name: str | None = None
    avatar_url: str | None = None
    auth_provider: str = "google"


def clear_jwks_cache() -> None:
    """Reset the in-memory JWKS cache (useful for tests and key rotation)."""
    _jwks_cache["keys"] = None
    _jwks_cache["fetched_at"] = 0.0
    _jwks_cache["url"] = ""


def fetch_jwks(*, force_refresh: bool = False) -> list[dict[str, Any]]:
    """Fetch and cache Supabase public signing keys (JWKS)."""
    settings = get_settings()
    if not settings.supabase_url:
        raise ServiceUnavailableError(
            "SUPABASE_URL is not configured.",
            error_code="auth_not_configured",
        )

    jwks_url = settings.supabase_jwks_url
    now = time.monotonic()
    is_fresh = (
        not force_refresh
        and _jwks_cache["keys"] is not None
        and _jwks_cache["url"] == jwks_url
        and (now - _jwks_cache["fetched_at"]) < settings.jwks_cache_ttl_seconds
    )
    if is_fresh:
        return _jwks_cache["keys"]

    try:
        response = httpx.get(jwks_url, timeout=10.0)
        response.raise_for_status()
        keys = response.json().get("keys", [])
    except Exception as exc:
        logger.warning("Failed to fetch Supabase JWKS from configured endpoint: %s", type(exc).__name__)
        raise ServiceUnavailableError(
            "Unable to fetch authentication signing keys.",
            error_code="jwks_unavailable",
        ) from exc

    if not isinstance(keys, list):
        raise ServiceUnavailableError(
            "Invalid JWKS response format.",
            error_code="jwks_invalid",
        )

    _jwks_cache["keys"] = keys
    _jwks_cache["fetched_at"] = now
    _jwks_cache["url"] = jwks_url
    return keys


def _find_signing_key(jwks: list[dict[str, Any]], kid: str | None) -> dict[str, Any] | None:
    if not kid:
        return None
    for key in jwks:
        if key.get("kid") == kid:
            return key
    return None


def _claims_to_user(claims: dict[str, Any]) -> AuthenticatedUser:
    sub = claims.get("sub")
    if not isinstance(sub, str) or not sub.strip():
        raise UnauthorizedError("Token is missing a valid subject identifier.")

    user_meta = claims.get("user_metadata") or {}
    if not isinstance(user_meta, dict):
        user_meta = {}
    app_meta = claims.get("app_metadata") or {}
    if not isinstance(app_meta, dict):
        app_meta = {}

    display_name = (
        user_meta.get("full_name")
        or user_meta.get("name")
        or None
    )
    avatar_url = (
        user_meta.get("avatar_url")
        or user_meta.get("picture")
        or None
    )
    provider = str(app_meta.get("provider") or "email").strip() or "email"

    email = claims.get("email")
    return AuthenticatedUser(
        user_id=sub.strip(),
        email=str(email).strip() if email else None,
        display_name=str(display_name).strip() if display_name else None,
        avatar_url=str(avatar_url).strip() if avatar_url else None,
        auth_provider=provider,
    )


def verify_supabase_token(token: str) -> AuthenticatedUser:
    """Verify a Supabase Bearer JWT using cached JWKS public keys."""
    settings = get_settings()
    if not settings.supabase_url:
        raise ServiceUnavailableError(
            "SUPABASE_URL is not configured.",
            error_code="auth_not_configured",
        )

    try:
        header = jwt.get_unverified_header(token)
    except JWTError as exc:
        raise UnauthorizedError("Invalid authentication token header.") from exc

    alg = header.get("alg")
    if alg not in _ALLOWED_ALGORITHMS:
        raise UnauthorizedError("Unsupported token signing algorithm.")

    kid = header.get("kid")
    jwks = fetch_jwks(force_refresh=False)
    signing_key = _find_signing_key(jwks, kid)
    if signing_key is None:
        # Handle key rotation once cleanly before rejecting.
        jwks = fetch_jwks(force_refresh=True)
        signing_key = _find_signing_key(jwks, kid)
    if signing_key is None:
        raise UnauthorizedError("Signing key for token was not found.")

    try:
        claims = jwt.decode(
            token,
            signing_key,
            algorithms=[alg],
            issuer=settings.supabase_issuer,
            audience=settings.supabase_jwt_audience,
        )
    except JWTError as exc:
        raise UnauthorizedError("Invalid or expired authentication token.") from exc

    return _claims_to_user(claims)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> AuthenticatedUser:
    """FastAPI dependency returning the verified authenticated student."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise UnauthorizedError("Missing Bearer authentication token.")
    return verify_supabase_token(credentials.credentials)


def get_current_profile(
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Profile:
    """Verify token and ensure the student's Profile row exists and stays synced."""
    return upsert_profile(
        db,
        user_id=user.user_id,
        email=user.email,
        display_name=user.display_name,
        avatar_url=user.avatar_url,
        auth_provider=user.auth_provider,
    )
