"""ASGI app object for servers that need one (e.g. uvicorn CLI).

Construction is fail-closed: AMOS_GATEWAY_WORKERS must be declared
and the process-singleton flock must be free, so `uvicorn
app.gateway_app:app --workers 4` cannot bring up 4 split-state
workers on one host. Prefer app.gateway_main (fixed workers=1).
"""
from app.gateway import create_app
app = create_app()
