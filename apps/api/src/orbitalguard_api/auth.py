"""Supabase JWT verification and optional/required operator authentication."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Annotated

import httpx
from fastapi import Depends, Header, HTTPException, status

from orbitalguard_api.config import get_settings


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: uuid.UUID
    email: str | None = None


# Short-lived token validation cache: token -> (AuthenticatedUser, expires_at_monotonic)
_TOKEN_CACHE: dict[str, tuple[AuthenticatedUser, float]] = {}
_CACHE_TTL_SECONDS = 60.0


def _verify_supabase_token(token: str) -> AuthenticatedUser:
    now = time.monotonic()
    cached = _TOKEN_CACHE.get(token)
    if cached is not None and cached[1] > now:
        return cached[0]

    settings = get_settings()
    if not settings.supabase_url or not (
        settings.supabase_anon_key or settings.supabase_service_role_key
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase authentication is not configured on the server",
        )

    api_key = settings.supabase_anon_key or settings.supabase_service_role_key
    try:
        resp = httpx.get(
            f"{settings.supabase_url.rstrip('/')}/auth/v1/user",
            headers={
                "apikey": api_key,
                "Authorization": f"Bearer {token}",
            },
            timeout=5.0,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Unable to reach Supabase auth service: {exc}",
        ) from exc

    if resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired Supabase access token",
        )

    data = resp.json()
    user_id = uuid.UUID(str(data["id"]))
    email = data.get("email")
    user = AuthenticatedUser(user_id=user_id, email=str(email) if email else None)
    _TOKEN_CACHE[token] = (user, now + _CACHE_TTL_SECONDS)
    return user


def get_optional_user(
    authorization: Annotated[str | None, Header()] = None,
) -> AuthenticatedUser | None:
    """Resolve authenticated Supabase user if Bearer token is present; enforce if AUTH_REQUIRED."""
    settings = get_settings()
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        if token:
            return _verify_supabase_token(token)

    if settings.auth_required:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required (Supabase Bearer token missing)",
        )
    return None


def require_user(
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
) -> AuthenticatedUser:
    """Strictly require an authenticated operator even when AUTH_REQUIRED is false."""
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sign in with Supabase to access this endpoint",
        )
    return user


def ensure_resource_access(
    owner_id: uuid.UUID | None,
    user: AuthenticatedUser | None,
    detail: str = "Resource not found",
) -> None:
    """Block cross-tenant access when a resource is owned by another operator."""
    if (
        owner_id is not None
        and (user is None or owner_id != user.user_id)
        and (user is not None or get_settings().auth_required)
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)
