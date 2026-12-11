#!/usr/bin/env python3
"""AMOS Cue single-account real verification, run ON the VPS host.
R10.3 Fix3, Lane D Revision 3.

State machine (persisted atomically, 600, parent-dir fsync, flock):
  intent -> provisional -> submitting -> planned -> done|failed
  submitting + any uncertain outcome -> outcome_unknown (query/manual
  recovery ONLY, never auto re-POST). Marker+intent persist BEFORE the
  PROVISIONAL registry flip; restart resumes the same marker/phase and
  never regenerates or restarts dispatch. Coordinator /plan has no
  server idempotency key: local marker search is recovery, NOT
  server exactly-once; acceptance requires DB evidence (exactly 1
  delivered turn + 1 completed dispatch + result marker).
Formal healthy/verified only after all evidence passes; terminal
failure reverts registry (revert failure is reported, never faked).
Registry invariant (Rev3): submit.verified=true ONLY together with
status=healthy, and ONLY in the final transition after result marker
+ DB evidence. Consumers MUST gate dispatch solely on the verified
capability flag; status=healthy with verified=false is an explicit,
permitted transition state and never means verified. The converse
(verified=true with any non-healthy status) must never be observable.
Hub has no atomic two-field operation, so set_registry is a
reconcile loop driven by OBSERVED server state: every mutation whose
outcome is ambiguous (transport loss, 408/429/5xx -- the server may
have committed before the response was lost) is followed by a fresh
GET, and the next step is chosen from what the server actually
shows, never inferred from the transport result. Safe ordering:
verified=false is written before any status downgrade, verified=true
is written last after status=healthy. Bounded retries; exhaustion or
a failed reconciliation read raises Uncertain with the phase
preserved for rerun (verified_ready/intent/provisional resume).
Exit: 0 pass, 2 key missing, 3 failed, 4 waiting/timeout/locked,
5 outcome_unknown.
"""
import fcntl, json, os, re, subprocess, sys, tempfile, time
import urllib.request, urllib.error, uuid

BASE = "http://127.0.0.1:8080"
ENV_PATH = "/opt/amos/.env"
STATE = "/root/.amos-cue-verify-state.json"
LOCK = "/root/.amos-cue-verify.lock"
BOUND = "dTxmctzOmfzDs4dmjLqQ1N"
API_CONTAINER = "amos-amos-api-1"
PG_CONTAINER = "amos-postgres-1"
TERMINAL = {"succeeded", "partial", "failed", "cancelled", "timed_out"}
WAITING = {"waiting_user", "waiting_external"}
UNKNOWN = {"unknown", "outcome_unknown"}

class Uncertain(Exception):
    """Transport/parse failure: server may or may not have acted."""
class Failed(Exception):
    pass
class PartialVisible(Exception):
    """Parent/child not yet paired: temporarily unsynced, not failure."""
class ManualReview(Exception):
    """Duplicate/linkage anomaly: human review, never auto-submit."""

def read_env():
    env = {}
    for line in open(ENV_PATH):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env

def api(method, path, token, body=None):
    """Returns (status, dict). Raises Uncertain on URLError/timeout/
    connection reset/non-JSON; HTTPError with JSON body returns status."""
    req = urllib.request.Request(BASE + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            try:
                return r.status, json.loads(raw or b"{}")
            except (ValueError, UnicodeDecodeError) as e:
                raise Uncertain(f"non-JSON response {method} {path}") from e
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw or b"{}")
        except (ValueError, UnicodeDecodeError) as ex:
            raise Uncertain(f"non-JSON HTTP {e.code} {method} {path}") from ex
    except (urllib.error.URLError, TimeoutError, ConnectionError,
            OSError) as e:
        raise Uncertain(f"transport {type(e).__name__} {method} {path}") from e

def check_query(code, what):
    """Submitted-task queries: ANY non-200 (401/403/404/408/422/429/5xx)
    is Uncertain once planned. HTTP status alone never proves the task
    is gone or triggers rollback; rerun queries the original task."""
    if code == 200:
        return
    raise Uncertain(f"{what} -> {code} (non-200 after submission)")

def save_state(state):
    d = os.path.dirname(STATE) or "."
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".amos-cue-state.")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(state, f); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, STATE); os.chmod(STATE, 0o600)
        dfd = os.open(d, os.O_DIRECTORY)
        try: os.fsync(dfd)
        finally: os.close(dfd)
    except BaseException:
        try: os.unlink(tmp)
        except OSError: pass
        raise

def load_state():
    if not os.path.exists(STATE):
        return {}
    with open(STATE) as f:
        return json.load(f)

def registry(token):
    code, cue = api("GET", "/agents/cue", token)
    if code != 200:
        raise Uncertain(f"GET /agents/cue -> {code}")
    return cue

class Ambiguous(Uncertain):
    """Mutation outcome unknown: server may have committed."""

def _observed(cue):
    caps = {c["name"]: c.get("verified")
            for c in cue.get("capabilities", [])}
    return cue.get("status"), caps.get("submit") is True

def _caps_for(cue, verified, note):
    caps = []
    for c in cue.get("capabilities", []):
        c = {k: c.get(k) for k in ("name", "direction", "verified",
             "evidence_url", "supports_status", "supports_result",
             "supports_cancel", "supports_stream", "supports_webhook",
             "notes")}
        if c["name"] == "submit":
            c["verified"] = verified; c["notes"] = note
        caps.append(c)
    return caps

def set_registry(token, verified, status, note, max_rounds=6):
    # Hard invariant, enforced here not by caller discipline:
    # verified=true is representable ONLY as final healthy state.
    if verified and status != "healthy":
        raise Failed(f"refusing submit.verified=true with status={status!r}; "
                     "verified is reserved for final healthy promotion")
    if status == "healthy" and not verified:
        raise Failed("refusing status=healthy with submit.verified=false")
    target = (status, verified)
    prev_status = None
    last_ambiguous = None

    def mutate(method, path, body, what):
        try:
            code, _ = api(method, path, token, body)
        except Uncertain as e:
            raise Ambiguous(f"{what}: response lost ({e})") from e
        if code == 200:
            return
        if code >= 500 or code in (408, 429):
            raise Ambiguous(f"{what} -> HTTP {code} (may have committed)")
        raise Failed(f"{what} -> HTTP {code} (definitive rejection)")

    def drive(goal_status, goal_verified, goal_note, rounds):
        """Reconcile observed state to goal; returns True if reached.
        Ambiguous mutations re-read and continue; definitive rejection
        propagates Failed; failed reconciliation read propagates
        Uncertain. Never infers commit/no-commit from transport."""
        nonlocal last_ambiguous
        for _ in range(rounds):
            cue = registry(token)  # fresh observed state each round
            obs_status, obs_verified = _observed(cue)
            if (obs_status, obs_verified) == (goal_status, goal_verified):
                return True
            try:
                if goal_verified:
                    if obs_verified:
                        # verified=true with wrong status: kill the
                        # flag first (invariant), then rebuild safely.
                        mutate("PUT", "/agents/cue/capabilities",
                               _caps_for(cue, False,
                                         "TRANSITION: clearing stale "
                                         "verified flag before promotion."),
                               "PUT capabilities verified=false")
                    elif obs_status != "healthy":
                        mutate("POST", "/agents/cue/status",
                               {"status": "healthy"}, "POST status healthy")
                    else:
                        mutate("PUT", "/agents/cue/capabilities",
                               _caps_for(cue, True, goal_note),
                               "PUT capabilities verified=true")
                else:
                    if obs_verified:
                        mutate("PUT", "/agents/cue/capabilities",
                               _caps_for(cue, False, goal_note),
                               "PUT capabilities verified=false")
                    elif obs_status != goal_status:
                        mutate("POST", "/agents/cue/status",
                               {"status": goal_status},
                               f"POST status {goal_status}")
                    else:
                        return True
            except Ambiguous as e:
                last_ambiguous = e
                print(f"registry mutation ambiguous ({e}); re-reading "
                      "server state to reconcile, not inferring")
                continue
        cue = registry(token)
        return _observed(cue) == (goal_status, goal_verified)

    cue = registry(token)
    prev_status = cue.get("status")
    try:
        reached = drive(status, verified, note, max_rounds)
    except Failed as e:
        # Definitive rejection: reconcile to a SAFE state from observed
        # state (verified=false; promotion also restores prior status),
        # then propagate. If safe-state drive itself fails, say so.
        safe_status = prev_status if (verified and prev_status
                                      and prev_status != "healthy") \
            else (status if not verified else "unverified")
        try:
            safe = drive(safe_status, False,
                         "TRANSITION FAILED: reconciled to safe "
                         "unverified state after definitive rejection.",
                         max_rounds)
        except Exception as se:
            raise Failed(f"{e}; SAFE-STATE RECONCILE ALSO FAILED "
                         f"({type(se).__name__}: {se}); observed state "
                         "unknown, rerun resumes and re-asserts") from e
        raise Failed(f"{e}; reconciled to safe state "
                     f"status={safe_status} verified=false "
                     f"(reached={safe})") from e
    if not reached:
        cue = registry(token)
        raise Uncertain(
            f"registry reconcile exhausted {max_rounds} rounds toward "
            f"{target}; observed={_observed(cue)} "
            f"last_ambiguous={last_ambiguous}; phase preserved, "
            "rerun re-asserts from observed state")
    cue = registry(token)
    if _observed(cue) != target:
        raise Uncertain(f"registry final re-read mismatch "
                        f"observed={_observed(cue)} target={target}")
    print(f"registry now: status={status} submit_verified={verified}")

def revert_registry(token, why):
    try:
        set_registry(token, False, "unverified",
                     f"Verification {why}; reverted from provisional.")
        return True
    except Exception as e:  # never fake a successful revert
        print(f"REGISTRY REVERT FAILED ({type(e).__name__}: {e}); "
              "registry may still be PROVISIONAL, manual fix required")
        return False

def finalize_failure(token, state, why):
    """Deterministic failure: revert PROVISIONAL registry with GET
    readback (inside set_registry), persist failed + revert evidence.
    Never called for outcome_unknown/waiting/timeout/verified_ready."""
    # Hard guard inside the function, not caller-dependent: uncertain /
    # in-flight states must never be rolled back by a query failure.
    if state.get("phase") in ("outcome_unknown", "manual_review",
                              "waiting", "submitting",
                              "verified_ready", "done"):
        print(f"finalize_failure refused for protected phase "
              f"{state.get('phase')}: state/Key/config kept ({why})")
        return 5
    reverted = None
    if state.get("phase") not in ("verified_ready", "done"):
        try:
            cue = registry(token)
            caps = {c["name"]: c.get("verified")
                    for c in cue.get("capabilities", [])}
            if cue.get("status") == "configured" or caps.get("submit"):
                reverted = revert_registry(token, why)
            else:
                reverted = True  # nothing provisional to revert
        except Exception as e:
            print(f"REGISTRY REVERT FAILED (cannot read registry: "
                  f"{type(e).__name__}: {e})")
            reverted = False
    state["phase"] = "failed"
    state["error"] = why
    state["registry_reverted"] = reverted
    try:
        save_state(state)
    except Exception as e:
        print(f"state persist failed during finalize: {e}; state={state}")
    print(f"FAILED finalized: {why}; registry_reverted={reverted}")
    return 3

def recover_by_marker(token, marker):
    code, tasks = api("GET", "/tasks", token)
    if code != 200 or not isinstance(tasks, list) \
            or not all(isinstance(t, dict) for t in tasks):
        raise Uncertain(f"GET /tasks -> {code} structure abnormal")
    hits = [t for t in tasks if marker in (t.get("objective") or "")]
    parents = [t for t in hits if not t.get("parent_task_id")]
    children = [t for t in hits if t.get("parent_task_id")]
    if len(parents) > 1 or len(children) > 1:
        raise ManualReview(
            f"marker recovery not unique: parents={len(parents)} "
            f"children={len(children)}")
    parent = parents[0] if parents else None
    child = children[0] if children else None
    if bool(parent) != bool(child):
        raise PartialVisible(
            "marker partially visible: "
            f"parent={'yes' if parent else 'no'} "
            f"child={'yes' if child else 'no'} (temporarily unsynced)")
    if parent and child:
        if child.get("parent_task_id") != parent.get("id"):
            raise ManualReview("recovered parent/child linkage mismatch")
        if child.get("agent_id") != "cue":
            raise ManualReview("recovered child agent_id is not cue")
    return parent, child

def db_evidence(child_id):
    """Strict: docker/psql exit codes, exact parse, exact statuses."""
    # Project task ids are uuid4().hex: exactly 32 lowercase hex chars.
    # Unvalidated API values never reach SQL/shell.
    if not re.fullmatch(r"[0-9a-f]{32}", child_id or ""):
        raise Failed(f"illegal child_task_id format: {child_id!r}")
    q = ("select 'turns',count(*),coalesce(string_agg(delivery_status,','),'') "
         "from adapter_turns where amos_task_id=:'cid';"
         "select 'dispatches',count(*),coalesce(string_agg(submit_status,','),'') "
         "from dispatches where task_id=:'cid';"
         "select 'cue_registry',status,coalesce(verified_at::text,'') "
         "from agents where agent_id='cue';")
    out = subprocess.run(["docker", "exec", PG_CONTAINER, "sh", "-c",
        'psql -v ON_ERROR_STOP=1 -v cid="$1" -U "$POSTGRES_USER" '
        '-d "$POSTGRES_DB" -tA -F"|" -c "$2"', "sh", child_id, q],
        capture_output=True, text=True, timeout=60)
    print("db evidence:\n" + (out.stdout.strip() or out.stderr.strip()[-300:]))
    if out.returncode != 0:
        raise Failed(f"psql/docker exit {out.returncode}")
    rows = {}
    for ln in out.stdout.strip().splitlines():
        p = ln.split("|")
        if len(p) != 3 or p[0] in rows:
            raise Failed(f"db evidence parse error: {ln!r}")
        rows[p[0]] = p[1:]
    if set(rows) != {"turns", "dispatches", "cue_registry"}:
        raise Failed(f"db evidence rows missing: {sorted(rows)}")
    try:
        turns_n, disp_n = int(rows["turns"][0]), int(rows["dispatches"][0])
    except ValueError as e:
        raise Failed("db evidence count not integer") from e
    ok = turns_n == 1 and rows["turns"][1] == "delivered" \
        and disp_n == 1 and rows["dispatches"][1] == "completed"
    return ok, rows

def binding_proof():
    snippet = (
        "import json;from app.adapters.manus_cue import ManusCueAdapter;"
        f"a=ManusCueAdapter(config={{'secret_ref':'env:MANUS_API_KEY',"
        f"'agent_task_id':'{BOUND}'}});"
        "h=a.health_check();b=a.check_binding();"
        "print(json.dumps({'health':h.status,'detail':h.detail,'binding':b}))")
    out = subprocess.run(["docker", "exec", API_CONTAINER,
                          "python", "-c", snippet],
                         capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise Failed(f"binding docker exec exit {out.returncode}: "
                     f"{out.stderr.strip()[-300:]}")
    print("binding check:", out.stdout.strip())
    try:
        proof = json.loads(out.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError) as e:
        raise Failed("binding proof non-JSON output") from e
    return proof["health"] == "healthy" and bool(proof["binding"].get("bound"))

def run_inner(token, preflight_only=False):
    state = load_state()  # persisted state BEFORE health/registry checks
    print(f"persisted phase={state.get('phase')} "
          f"marker={state.get('marker')}")
    env = read_env()
    manus = env.get("MANUS_API_KEY", "")
    key_present = bool(manus) and not manus.startswith("CHANGE_ME")
    print(f"MANUS_API_KEY in .env: {'SET' if key_present else 'EMPTY/MISSING'}")
    code, health = api("GET", "/health", token)
    print(f"GET /health -> {code} {health.get('status')}")
    cue = registry(token)
    caps = {c["name"]: c.get("verified") for c in cue.get("capabilities", [])}
    print(f"registry cue: adapter={cue.get('adapter_type')} "
          f"status={cue.get('status')} caps_verified={caps}")
    if not key_present:
        print("BLOCKED: inject MANUS_API_KEY first (amos-cue-inject.sh).")
        return 2
    if preflight_only:
        print("preflight ok"); return 0

    phase = state.get("phase")
    if phase == "plan_intent":  # R2 compat: intent existed pre-provisional
        phase = state["phase"] = "intent"
    if phase == "done":
        print("already verified:", state); return 0
    if phase == "verified_ready":
        # Evidence already passed and persisted; only finish Registry.
        print("resuming verified_ready: registry final update only, "
              "no dispatch, same marker", state.get("marker"))
        set_registry(token, True, "healthy",
            "FORMALLY VERIFIED: coordinator->Manus adapter->Cue agent->"
            "worker auto collect passed, marker "
            f"{state['marker']}; 1 delivered turn, 1 completed dispatch.")
        state["phase"] = "done"; save_state(state)
        print("VERDICT: SUCCEEDED, cue formally verified (recovered)")
        return 0
    if phase == "failed":
        print("previous verification failed; manual reset of state file "
              "required before any new attempt:", state); return 3

    if not state.get("marker"):
        # 1) persist marker+intent BEFORE any registry change
        state = {"marker": "AMOS-CUE-VERIFY-" + uuid.uuid4().hex[:12],
                 "phase": "intent"}
        save_state(state)
        phase = "intent"
    print(f"state: phase={phase} marker={state['marker']} "
          f"parent={state.get('parent_task_id')} "
          f"child={state.get('child_task_id')}")

    if phase == "intent":
        # Detect pre-existing PROVISIONAL from a crashed earlier run:
        # registry already configured (verified=false) still counts as
        # provisional-in-progress; we simply re-run binding proof and
        # re-assert provisional, same marker. A stale verified=true
        # from pre-Rev2 runs is corrected to false by this re-assert.
        if not binding_proof():
            print("FAILED: binding proof; registry untouched, no task.")
            return finalize_failure(token, state, "binding proof failed")
        # PROVISIONAL: verified stays False (machine-readable) until
        # result marker + DB evidence pass in the final transition.
        set_registry(token, False, "configured",
            "PROVISIONAL: binding proof passed, real dispatch "
            f"verification in progress marker {state['marker']}; "
            "not formally verified yet.")
        state["phase"] = phase = "provisional"
        save_state(state)

    if phase == "provisional":
        parent, child = recover_by_marker(token, state["marker"])
        if parent and child:
            state.update(parent_task_id=parent["id"],
                         child_task_id=child["id"], phase="planned")
            save_state(state); phase = "planned"
            print("recovered existing plan by marker (no POST)")
        else:
            # Persist submitting BEFORE the one and only POST.
            state["phase"] = phase = "submitting"
            save_state(state)
            objective = (f"[{state['marker']}] Reply with exactly this "
                         "marker and one short sentence confirming you "
                         "received this task via AMOS. Do not use tools, "
                         "do not browse, do not create files.")
            try:
                code, plan = api("POST", "/coordinator/plan", token,
                                 {"objective": objective,
                                  "required_agents": ["cue"],
                                  "requester": "muse"})
            except Uncertain as e:
                state["phase"] = "outcome_unknown"
                state["error"] = str(e); save_state(state)
                print(f"OUTCOME UNKNOWN after POST ({e}); persisted. "
                      "Rerun only queries/recovers, never re-POSTs.")
                return 5
            print(f"POST /coordinator/plan -> {code} "
                  f"status={plan.get('status')} "
                  f"selected={plan.get('selected')} "
                  f"problems={plan.get('problems')}")
            if code >= 500 or code in (408, 429):
                state["phase"] = "outcome_unknown"
                state["error"] = f"plan HTTP {code}"; save_state(state)
                print("OUTCOME UNKNOWN (retryable POST); never re-POST.")
                return 5
            # Whitelist per real contract (api.py/coordinator.py):
            # plan handler always returns 201 blocked/planned; only
            # AUTH 401/403 (before handler) or 422 validation prove no
            # task creation, and only with FastAPI detail structure.
            # 201 blocked with problems list proves no child dispatch.
            definitive_reject = (
                (code in (401, 403) and isinstance(plan.get("detail"), str))
                or (code == 422 and isinstance(plan.get("detail"), list))
                or (code == 201 and plan.get("status") == "blocked"
                    and isinstance(plan.get("problems"), list)
                    and plan["problems"]
                    and not plan.get("children")))
            if definitive_reject:
                # Provably no child dispatch: unified finalize.
                state["phase"] = "deterministic_failure"
                return finalize_failure(token, state, "plan rejected")
            _pid = plan.get("parent_task_id")
            _children = plan.get("children")
            _ids_ok = (
                isinstance(_pid, str)
                and re.fullmatch(r"[0-9a-f]{32}", _pid)
                and isinstance(_children, list) and len(_children) == 1
                and isinstance(_children[0], str)
                and re.fullmatch(r"[0-9a-f]{32}", _children[0]))
            if code != 201 or plan.get("status") != "planned" or not _ids_ok:
                # 201/malformed: server may have created the task.
                state["phase"] = "outcome_unknown"
                state["error"] = f"plan malformed response HTTP {code}"
                state["plan_response_evidence"] = {
                    k: plan.get(k) for k in
                    ("status", "parent_task_id", "children", "selected")}
                save_state(state)
                print("OUTCOME UNKNOWN (malformed 201); recover by "
                      "marker only, never re-POST, no rollback.")
                return 5
            state.update(parent_task_id=plan["parent_task_id"],
                         child_task_id=plan["children"][0], phase="planned")
            save_state(state); phase = "planned"

    if phase in ("submitting", "outcome_unknown", "manual_review"):
        # Query/recover ONLY. Marker not visible yet != not submitted.
        parent, child = recover_by_marker(token, state["marker"])
        if parent and child:
            state.update(parent_task_id=parent["id"],
                         child_task_id=child["id"], phase="planned")
            save_state(state); phase = "planned"
            print("recovered original plan by marker (no re-POST)")
        else:
            state["phase"] = "outcome_unknown"; save_state(state)
            print("OUTCOME UNKNOWN: original submission not yet visible; "
                  "manual/query recovery only, auto re-POST forbidden.")
            return 5

    assert phase == "planned" and state.get("child_task_id"), state
    deadline = time.time() + 20 * 60; last = None
    while time.time() < deadline:
        code, task = api("GET", f"/tasks/{state['child_task_id']}", token)
        check_query(code, "GET child")
        st = task.get("status")
        if st != last:
            print(f"child status: {st}"); last = st
        if st in UNKNOWN:
            state["phase"] = "outcome_unknown"; save_state(state)
            print("UNKNOWN task outcome; manual inspection, no resubmit.")
            return 5
        if st in TERMINAL:
            code, result = api("GET",
                f"/tasks/{state['child_task_id']}/result", token)
            check_query(code, "GET result")
            print("result:", json.dumps(result, ensure_ascii=False)[:2000])
            marker_ok = state["marker"] in json.dumps(
                result, ensure_ascii=False)
            try:
                once_ok, _rows = db_evidence(state["child_task_id"])
            except Failed as e:
                print(f"DB evidence FAILED: {e}; not marking healthy")
                return finalize_failure(token, state,
                                        f"db evidence failure: {e}")
            print(f"marker_in_result={marker_ok} db_evidence_ok={once_ok}")
            if st == "succeeded" and marker_ok and once_ok:
                state["phase"] = "verified_ready"
                state["evidence"] = {"child_status": st,
                                     "marker_in_result": True,
                                     "db_evidence_ok": True}
                save_state(state)  # persist BEFORE registry update
                set_registry(token, True, "healthy",
                    "FORMALLY VERIFIED: coordinator->Manus adapter->Cue "
                    "agent->worker auto collect passed, marker "
                    f"{state['marker']}; 1 delivered turn, 1 completed "
                    "dispatch.")
                state["phase"] = "done"; save_state(state)
                print("VERDICT: SUCCEEDED, cue formally verified")
                return 0
            print(f"VERDICT: {st.upper()}")
            return finalize_failure(token, state, f"terminal {st}")
        time.sleep(15)
    print("TIMEOUT: waiting/running; rerun resumes original task only.")
    return 4

def run(token, preflight_only=False):
    try:
        return run_inner(token, preflight_only)
    except Uncertain as e:
        state = load_state()
        if state.get("phase") in ("intent", "provisional",
                                  "verified_ready"):
            # No dispatch may exist yet (intent/provisional) or evidence
            # already passed (verified_ready): registry ambiguity must
            # NOT destroy the resumable phase. Keep it, exit 5, rerun
            # reconciles registry from observed server state.
            state["error"] = str(e); save_state(state)
            print(f"UNCERTAIN (registry/transport) in resumable phase "
                  f"{state.get('phase')}: {e}; phase preserved, rerun "
                  "reconciles, no dispatch created or repeated")
            return 5
        if state.get("phase") in ("submitting", "planned",
                                  "outcome_unknown", "manual_review"):
            state["phase"] = "outcome_unknown"; state["error"] = str(e)
            save_state(state)
            print(f"OUTCOME UNKNOWN: {e}; ids/marker/Key/Registry "
                  "kept, rerun queries original only, never re-POST")
            return 5
        print(f"UNCERTAIN before submission: {e}; state={state}")
        return 5
    except PartialVisible as e:
        state = load_state()
        state["phase"] = "outcome_unknown"; state["error"] = str(e)
        save_state(state)
        print(f"OUTCOME UNKNOWN (partial visibility): {e}; key/config "
              "kept, rerun queries same marker only, never re-POST")
        return 5
    except ManualReview as e:
        state = load_state()
        state["phase"] = "manual_review"; state["error"] = str(e)
        save_state(state)
        print(f"MANUAL REVIEW: {e}; key/config kept, no submit/accept")
        return 5
    except Failed as e:
        state = load_state()
        if state.get("phase") in ("verified_ready", "done"):
            print(f"FAILED after evidence passed ({e}); state kept "
                  f"for recovery: {state}")
            return 3
        return finalize_failure(token, state, str(e))

def main():
    lock_fd = os.open(LOCK, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("another verification is running (lock held)"); return 4
    token = read_env().get("ADMIN_BOOTSTRAP_TOKEN", "")
    try:
        return run(token, "--preflight" in sys.argv)
    except Uncertain as e:
        # Uncertain outside submitting: state already persisted; if a
        # submission may exist, force outcome_unknown.
        try:
            state = load_state()
            if state.get("phase") in ("submitting", "planned"):
                state["phase"] = "outcome_unknown"
                state["error"] = str(e); save_state(state)
            print(f"UNCERTAIN: {e}; state={state}; no auto re-POST")
        except Exception as e2:
            print(f"UNCERTAIN: {e}; state persist also failed: {e2}")
        return 5
    except Exception as e:
        try:
            state = load_state()
        except Exception:
            state = {}
        if state.get("phase") in ("verified_ready", "done",
                                  "outcome_unknown", "manual_review"):
            print(f"FAILED: {type(e).__name__}: {e}; preserved {state}")
            return 3
        return finalize_failure(token, state,
                                f"{type(e).__name__}: {e}")

if __name__ == "__main__":
    sys.exit(main())
