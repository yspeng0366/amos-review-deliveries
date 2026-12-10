"""secret_ref validation — the single unified validator used by the API
schemas (AgentCreate / AgentUpdate) and by the Registry service layer.

A secret_ref is a REFERENCE to a credential held elsewhere, never the
credential itself. Only two formats are accepted:

  env:ENVIRONMENT_VARIABLE_NAME   (uppercase letters, digits, underscore;
                                   must start with a letter or underscore)
  vault://<path>                  (non-empty path, no whitespace)

Anything else — API keys, tokens, passwords, bare strings — is rejected.
Error messages deliberately never include the submitted value, so a
rejected credential cannot leak into logs, audit rows, or API responses
through an error message.
"""
import re

_ENV_RE = re.compile(r"^env:[A-Z_][A-Z0-9_]*$")
_VAULT_RE = re.compile(r"^vault://[A-Za-z0-9][A-Za-z0-9._\-/]*$")

def is_valid_secret_ref(value) -> bool:
    if value is None:
        return True
    if not isinstance(value, str) or not value or " " in value:
        return False
    return bool(_ENV_RE.match(value) or _VAULT_RE.match(value))

def validate_secret_ref(value):
    """Returns the value if it is an accepted reference, else raises
    ValueError with a value-free message."""
    if value is None:
        return value
    if not is_valid_secret_ref(value):
        raise ValueError("secret_ref must be a credential reference (env:NAME or vault://...), not a credential value")
    return value
