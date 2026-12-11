"""Only supported Gateway entrypoint (GA-R2-1).

Hard-codes a single uvicorn worker: rate-limit/session state is
single-process memory. There is deliberately no --workers option and
extra CLI arguments are refused, so deployment cannot silently scale
to multiple workers. Cross-host replicas remain prohibited until a
shared limiter/session backend exists (the singleton flock only
covers one host).
"""
import os, sys

def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv:
        raise SystemExit(f"gateway_main takes no arguments (got {argv}); "
                         "worker count is fixed at 1")
    os.environ["AMOS_GATEWAY_WORKERS"] = "1"
    os.environ.setdefault("AMOS_GATEWAY_LOCK_PATH",
                          "/tmp/amos-gateway-singleton.lock")
    import uvicorn
    from app.gateway import create_app
    uvicorn.run(create_app(), host="127.0.0.1",
                port=int(os.environ.get("AMOS_GATEWAY_PORT", "8765")),
                workers=1)

if __name__ == "__main__":
    main()
