"""
Clerk JWT authentication utilities.

Validates tokens issued by Clerk using RS256 + JWKS endpoint verification.
"""

import jwt
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientError
from functools import lru_cache

from app.core.config import get_settings


class ClerkAuthError(Exception):
    """Raised when Clerk authentication fails."""
    pass


class CurrentUser:
    """Represents the authenticated user extracted from a verified Clerk token."""

    def __init__(self, user_id: str, groups: list[str], email: str | None = None):
        self.user_id = user_id
        self.groups = groups
        self.email = email

    def __repr__(self):
        return f"CurrentUser(user_id={self.user_id}, groups={self.groups}, email={self.email})"


@lru_cache(maxsize=1)
def _get_jwks_client() -> PyJWKClient:
    """
    Build and cache a JWKS client pointed at Clerk's public key endpoint.

    PyJWKClient caches fetched keys internally and automatically refetches
    when it encounters an unknown kid (handles Clerk key rotation).
    """
    settings = get_settings()
    if not settings.clerk_jwks_url:
        raise ClerkAuthError(
            "CLERK_JWKS_URL is not configured. "
            "Set it to https://<your-instance>.clerk.accounts.dev/.well-known/jwks.json"
        )
    return PyJWKClient(settings.clerk_jwks_url, cache_keys=True)


def validate_clerk_token(token: str) -> CurrentUser:
    """
    Validate a Clerk JWT token and extract user information.

    Verifies the RS256 signature against Clerk's JWKS endpoint, validates
    expiry, and extracts user_id and groups from claims.

    Args:
        token: Raw JWT string from the Authorization Bearer header.

    Returns:
        CurrentUser with user_id, groups, and email.

    Raises:
        ClerkAuthError: If the token is invalid, expired, or misconfigured.
    """
    settings = get_settings()

    if not settings.auth_enabled:
        # Development only — never set AUTH_ENABLED=false in production
        return CurrentUser(user_id="dev-user", groups=["*"], email="dev@localhost")

    try:
        jwks_client = _get_jwks_client()

        # Looks up the key matching the token's 'kid' header claim; refetches
        # JWKS automatically if kid is unknown (handles key rotation).
        signing_key = jwks_client.get_signing_key_from_jwt(token)

        decode_kwargs: dict = {
            "key": signing_key.key,
            "algorithms": ["RS256"],
            "options": {"require": ["sub", "exp", "iat"]},
        }

        # Pass audience only when explicitly configured (standard Clerk session
        # tokens don't include 'aud'; JWT templates may add a custom audience).
        if settings.clerk_jwt_audience:
            decode_kwargs["audience"] = settings.clerk_jwt_audience

        # Validate issuer when configured — prevents tokens from a different
        # Clerk instance being accepted by this backend.
        if settings.clerk_issuer:
            decode_kwargs["issuer"] = settings.clerk_issuer

        payload = jwt.decode(token, **decode_kwargs)

    except jwt.ExpiredSignatureError:
        raise ClerkAuthError("Token has expired")
    except (PyJWKClientError, jwt.InvalidTokenError, Exception) as exc:
        # Never surface internal jwt/JWKS error details to callers.
        raise ClerkAuthError("Authentication failed") from exc

    user_id: str = payload["sub"]

    # Groups come from a custom claim injected via a Clerk JWT template.
    # Fallback: if using Clerk Organizations, org_role is present as e.g.
    # "org:admin" — strip the "org:" prefix to get a usable role name.
    groups: list[str] = payload.get("groups", [])
    if not groups and "org_role" in payload:
        groups = [payload["org_role"].split(":")[-1]]

    email: str | None = payload.get("email")

    return CurrentUser(user_id=user_id, groups=groups, email=email)
