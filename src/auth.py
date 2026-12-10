"""Admin Bearer auth.

- Token is read from ADMIN_BOOTSTRAP_TOKEN at request time (never logged,
  never returned in any response).
- Comparison uses secrets.compare_digest (constant-time).
- If no valid token is configured (unset, empty, or the placeholder from
  .env.example), business endpoints refuse to serve (503) instead of
  running unprotected.
"""
import os, secrets
from fastapi import Header, HTTPException

PLACEHOLDERS = {"", "CHANGE_ME", "CHANGE_ME_GENERATE_RANDOM", "CHANGE_ME_GENERATE_A_RANDOM_TOKEN"}

def check_auth_config() -> dict:
    """Startup/config self-check: reports only WHETHER a valid admin token
    is configured. Never returns or logs the token value."""
    return {"admin_token_configured": configured_token() is not None,
            "business_api_enabled": configured_token() is not None}

def configured_token() -> str | None:
    t = os.environ.get("ADMIN_BOOTSTRAP_TOKEN", "")
    if t in PLACEHOLDERS or t.startswith("CHANGE_ME"):
        return None
    return t

def require_admin(authorization: str | None = Header(default=None)):
    token = configured_token()
    if token is None:
        raise HTTPException(status_code=503, detail="admin token not configured; business API disabled")
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    presented = authorization[len("Bearer "):]
    if not secrets.compare_digest(presented, token):
        raise HTTPException(status_code=401, detail="invalid token")
    return True
