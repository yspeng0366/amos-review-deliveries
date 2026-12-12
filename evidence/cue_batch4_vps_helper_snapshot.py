#!/usr/bin/env python3
"""VPS-side helper, fed via ssh stdin. Reads admin token from /opt/amos/.env
inside the VPS process only; never prints it."""
import hashlib, json, os, re, subprocess, sys, urllib.request, urllib.error
from datetime import datetime, timezone

BASE = "http://127.0.0.1:8080"

def token():
    for line in open("/opt/amos/.env"):
        line = line.strip()
        if line.startswith("ADMIN_BOOTSTRAP_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("admin token not found in env file")

def api(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Authorization", "Bearer " + token())
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        raw = e.read().decode(errors="replace")
        try:
            payload = json.loads(raw or "{}")
        except Exception:
            payload = {"raw": raw[:500]}
        return e.code, payload

# Strict identifier formats. Values failing these never reach SQL at all.
# request_id is a provider UUID (production rows, e.g. delivered turn detail);
# task ids are hex/uuid-shaped. Anything else fails closed before any query.
REQUEST_ID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

def validate_request_id(rid):
    if not isinstance(rid, str) or not REQUEST_ID_RE.match(rid):
        raise SystemExit("request_id format rejected (not a UUID); refusing query")
    return rid

def validate_task_id(tid):
    if not isinstance(tid, str) or not TASK_ID_RE.match(tid):
        raise SystemExit("task id format rejected; refusing query")
    return tid

def psql(sql, params=None):
    """Run read-only SQL fed on stdin. Dynamic values are bound as psql
    variables and referenced in SQL only as :'name' quoted-literal
    placeholders; Python never interpolates a value into the SQL text.
    Callers additionally strict-format-validate every bound value."""
    argv = ["docker", "exec", "-i", "amos-postgres-1", "psql", "-U", "amos", "-d", "amos",
            "-v", "ON_ERROR_STOP=1", "-At", "-F", "|"]
    for name, value in (params or {}).items():
        if not re.match(r"^[a-z_][a-z0-9_]*$", name):
            raise SystemExit(f"bad psql variable name {name!r}")
        argv += ["-v", f"{name}={value}"]
    out = subprocess.run(argv, input="SET default_transaction_read_only=on;\n" + sql + ";\n",
                         capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        raise SystemExit(f"psql failed: {out.stderr[:500]}")
    return [l for l in out.stdout.strip().splitlines() if l and l != "SET"]

COUNTS_SQL = """SELECT (SELECT count(*) FROM tasks),(SELECT count(*) FROM dispatches),
(SELECT count(*) FROM adapter_turns),
(SELECT count(*) FROM adapter_turns WHERE delivery_status='delivered'),
(SELECT count(*) FROM tasks WHERE status='succeeded'),
(SELECT count(*) FROM tasks WHERE status='unknown'),
(SELECT count(*) FROM tasks WHERE status IN ('running','queued','submitted','dispatched')),
(SELECT version_num FROM alembic_version LIMIT 1)"""

def counts():
    row = psql(COUNTS_SQL)[0].split("|")
    keys = ["tasks", "dispatches", "turns", "delivered", "succeeded", "unknown", "in_flight", "alembic"]
    return {k: (v if k == "alembic" else int(v)) for k, v in zip(keys, row)}

def containers():
    names = subprocess.run(["docker", "ps", "--format", "{{.Names}}"],
                           capture_output=True, text=True, timeout=30).stdout.split()
    out = {}
    for n in sorted(names):
        rc = subprocess.run(["docker", "inspect", "-f", "{{.RestartCount}}|{{.State.Status}}|{{.Image}}", n],
                            capture_output=True, text=True, timeout=30).stdout.strip()
        parts = rc.split("|")
        out[n] = {"restart_count": int(parts[0]), "state": parts[1], "image": parts[2][:19]}
    return out

def baseline():
    hs, health = api("GET", "/health")
    rs, ready = api("GET", "/ready")
    as_, cue = api("GET", "/agents/cue")
    reg = psql("SELECT status,count(*) FROM agents GROUP BY status ORDER BY status")
    caps = psql("SELECT name,verified FROM agent_capabilities WHERE agent_id='cue' ORDER BY name")
    return {
        "at_utc": datetime.now(timezone.utc).isoformat(),
        "health": [hs, health.get("status")], "ready": [rs, ready.get("status")],
        "cue_http": as_,
        "cue": {k: cue.get(k) for k in ("agent_id", "adapter_type", "status", "revision", "verified_at")},
        "cue_capabilities_db": caps,
        "registry_by_status": reg,
        "tasks_by_status": psql("SELECT status,count(*) FROM tasks GROUP BY status ORDER BY status"),
        "counts": counts(),
        "containers": containers(),
    }

def backup():
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    os.makedirs("/root/amos-backups", mode=0o700, exist_ok=True)
    path = f"/root/amos-backups/amos-db-cue-batch4-{ts}.dump"
    with open(path, "wb") as f:
        p = subprocess.run(["docker", "exec", "amos-postgres-1", "pg_dump", "-U", "amos",
                            "-d", "amos", "-Fc", "--no-owner", "--no-privileges"],
                           stdout=f, stderr=subprocess.PIPE, timeout=300)
    if p.returncode != 0:
        raise SystemExit("pg_dump failed: " + p.stderr.decode(errors="replace")[:500])
    os.chmod(path, 0o600)
    data = open(path, "rb").read()
    lst = subprocess.run(["docker", "exec", "-i", "amos-postgres-1", "pg_restore", "--list"],
                         input=data, capture_output=True, timeout=120)
    lines = lst.stdout.decode(errors="replace").splitlines()
    toc = [l for l in lines if "TOC Entries" in l]
    table_data = [l for l in lines if "TABLE DATA" in l]
    return {"path": path, "bytes": len(data), "mode": oct(os.stat(path).st_mode & 0o777),
            "sha256": hashlib.sha256(data).hexdigest(),
            "pg_restore_list_exit": lst.returncode,
            "toc_entries_line": toc[0].strip() if toc else None,
            "table_data_entries": len(table_data),
            "at_utc": datetime.now(timezone.utc).isoformat()}

def task_detail(parent):
    validate_task_id(parent)
    ps, parent_t = api("GET", f"/tasks/{parent}")
    rows = psql("SELECT task_id,status,agent_id,coalesce(provider_ref,''),requester,"
                "coalesce(completed_at::text,''),coalesce(error::text,'') FROM tasks "
                "WHERE parent_task_id=:'parent' ORDER BY created_at", {"parent": parent})
    children = []
    for r in rows:
        cid, status, agent, pref, requester, completed, error = (r.split("|") + [""] * 7)[:7]
        validate_task_id(cid)
        disp = psql("SELECT agent_id,coalesce(provider_ref,''),submit_status FROM dispatches WHERE task_id=:'cid'", {"cid": cid})
        turns = psql("SELECT id,agent_id,coalesce(provider_ref,''),delivery_status FROM adapter_turns WHERE amos_task_id=:'cid' ORDER BY created_at,id", {"cid": cid})
        events = psql("SELECT event_type,created_at::text FROM task_events WHERE task_id=:'cid' ORDER BY created_at,id", {"cid": cid})
        turn_rids = psql("SELECT delivery_status,coalesce(detail->>'request_id','') FROM adapter_turns WHERE amos_task_id=:'cid'", {"cid": cid})
        submitted_rids = psql("SELECT coalesce(detail->'detail'->>'request_id',''),coalesce(detail->>'provider_ref','') FROM task_events WHERE task_id=:'cid' AND event_type='submitted'", {"cid": cid})
        defer_rows = psql("SELECT id,event_type,created_at::text,coalesce(detail->>'turn_id',''),coalesce(detail->>'agent_id','') FROM task_events WHERE task_id=:'cid' AND event_type='dispatch_deferred_conversation_busy' ORDER BY created_at,id", {"cid": cid})
        global_rid_counts = {}
        for row in turn_rids:
            rid = row.split("|")[-1]
            if rid:
                validate_request_id(rid)
                global_rid_counts[rid] = int(psql(
                    "SELECT count(*) FROM adapter_turns WHERE detail->>'request_id'=:'rid'",
                    {"rid": rid})[0])
        cs, child_t = api("GET", f"/tasks/{cid}")
        result = child_t.get("result") if isinstance(child_t, dict) else None
        children.append({
            "child": cid, "status": status, "agent_id": agent, "provider_ref_db": pref,
            "requester": requester, "completed_at": completed, "error": error[:300],
            "dispatches": disp, "turns": turns, "events": events, "defer_event_rows": defer_rows, "turn_request_ids": turn_rids, "submitted_request_ids": submitted_rids, "global_request_id_counts": global_rid_counts,
            "result_text": (result.get("text") or result.get("summary") or json.dumps(result, ensure_ascii=False)[:4000])
                           if isinstance(result, dict) else (str(result)[:4000] if result else None),
            "result_keys": sorted(result.keys()) if isinstance(result, dict) else None,
        })
    return {"parent_http": ps,
            "parent": {k: parent_t.get(k) for k in ("task_id", "status", "requester", "completed_at", "error")}
                      if isinstance(parent_t, dict) else parent_t,
            "children": children, "counts": counts(),
            "at_utc": datetime.now(timezone.utc).isoformat()}

def main():
    cmd = sys.argv[1]
    arg = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    if cmd == "baseline":
        out = baseline()
    elif cmd == "backup":
        out = backup()
    elif cmd == "plan":
        status, payload = api("POST", "/coordinator/plan", arg)
        out = {"http": status, "payload": {k: payload.get(k) for k in
               ("parent_task_id", "status", "selected", "children", "problems")} if isinstance(payload, dict) else payload,
               "excluded_count": len(payload.get("excluded") or {}) if isinstance(payload, dict) else None,
               "at_utc": datetime.now(timezone.utc).isoformat()}
    elif cmd == "run":
        status, payload = api("POST", f"/coordinator/run/{arg['parent']}")
        out = {"http": status,
               "payload": {k: payload.get(k) for k in ("parent_task_id", "status")} if isinstance(payload, dict) else payload,
               "children_status": [(c.get("task_id"), c.get("status"))
                                   for c in ((payload.get("synthesis") or {}).get("children") or [])]
                                  if isinstance(payload, dict) else None,
               "at_utc": datetime.now(timezone.utc).isoformat()}
    elif cmd == "task":
        out = task_detail(arg["parent"])
    elif cmd == "counts":
        out = {"counts": counts(), "at_utc": datetime.now(timezone.utc).isoformat()}
    else:
        raise SystemExit(f"unknown cmd {cmd}")
    print(json.dumps(out, ensure_ascii=False))

if __name__ == "__main__":
    main()
