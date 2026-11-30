"""Checking a Supabase access token without asking Supabase.

The project signs tokens with an asymmetric key (ES256) and publishes the
public half at /auth/v1/.well-known/jwks.json, so the signature, expiry,
audience and issuer can all be checked here. That replaces a round trip to
GoTrue on every authenticated request - measured at the single largest fixed
cost of a request once the database was close by.

A valid signature is not the whole answer: it cannot know the session was
ended. `get_current_user` pairs this with a look at auth.sessions, which keeps
logout and password changes taking effect immediately.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from functools import lru_cache

import jwt

from app.core.config import settings

# Tokens this project issues. Listing them pins the check: a token claiming
# "none" or an HMAC algorithm is refused rather than trusted.
_ALGORITHMS = ["ES256", "RS256"]
_AUDIENCE = "authenticated"
# Small enough not to matter for expiry (tokens live an hour), large enough
# for ordinary clock drift between GoTrue and this server.
_CLOCK_LEEWAY_SECONDS = 30


class TokenInvalid(Exception):
    """The token is not one this project issued, or it has expired."""


class KeysUnavailable(Exception):
    """The signing keys could not be fetched, so nothing can be decided."""


@dataclass(frozen=True)
class TokenClaims:
    user_id: uuid.UUID
    session_id: uuid.UUID
    # Authenticator assurance level. "aal1" after a password (or any single
    # factor), "aal2" once a second factor - here an authenticator app's
    # code - has been verified on this session. GoTrue signs it into every
    # token and keeps it across refreshes, so it is as trustworthy as `sub`.
    aal: str = "aal1"


def _auth_base() -> str:
    return f"{settings.supabase_url.rstrip('/')}/auth/v1"


@lru_cache(maxsize=1)
def _jwks_client() -> jwt.PyJWKClient:
    # Keys are cached for an hour. An unknown `kid` makes PyJWKClient refetch
    # once, so a key rotation is picked up without waiting for the hour.
    return jwt.PyJWKClient(
        f"{_auth_base()}/.well-known/jwks.json",
        cache_keys=True,
        lifespan=3600,
        timeout=10,
    )


def verify(token: str) -> TokenClaims:
    # BASELINE: every request is checked with GoTrue over the network, as
    # before local verification existed.
    from app.core.supabase_client import get_supabase

    try:
        get_supabase().auth.get_user(token)
    except Exception as exc:  # noqa: BLE001
        raise TokenInvalid(str(exc)) from exc

    try:
        signing_key = _jwks_client().get_signing_key_from_jwt(token)
    except jwt.PyJWKClientConnectionError as exc:
        raise KeysUnavailable(str(exc)) from exc
    except (jwt.PyJWKClientError, jwt.PyJWTError) as exc:
        raise TokenInvalid(str(exc)) from exc

    try:
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=_ALGORITHMS,
            audience=_AUDIENCE,
            issuer=_auth_base(),
            options={"require": ["exp", "sub", "session_id"]},
            # GoTrue's clock and ours are never exactly equal. Without
            # leeway a token is refused as "not yet valid (iat)" for as long
            # as this server runs behind: measured 3 s on a dev PC, which
            # broke every request made straight after sign-in.
            leeway=_CLOCK_LEEWAY_SECONDS,
        )
        return TokenClaims(
            user_id=uuid.UUID(claims["sub"]),
            session_id=uuid.UUID(claims["session_id"]),
            aal=claims.get("aal") or "aal1",
        )
    except (jwt.PyJWTError, ValueError) as exc:
        raise TokenInvalid(str(exc)) from exc
