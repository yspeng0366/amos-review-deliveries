#!/usr/bin/env python3
"""Rev14 offline negative-control tests for Cue batch4 remaining-6 plan.

Runnable from the delivery repo:  python3 evidence/cue_batch4_rev14_offline_tests.py
Loads the shipped orchestrator/helper snapshots next to this file, stubs the
credential import, and exercises validate_resume_ledger / request_id_problems /
provider_scan / helper SQL binding with fixtures only. No network, no VPS,
no provider API, no dispatch.

Schema basis for detail field paths (production source, amos-hub-impl):
- adapter_turns.detail->>'request_id': manus_cue.py mark delivered with
  detail={"request_id": resp.get("request_id")}; real delivered rows carry a
  UUID there (batch4 wave1 evidence rows).
- task_events submitted detail->'detail'->>'request_id' and
  detail->>'provider_ref': tasks.py _event(task, "submitted",
  {"provider_ref": ..., "submit_status": ..., "detail": result.detail}) and
  manus_cue SubmitResult.detail carries "request_id".
"""
import copy, importlib.util, pathlib, shutil, subprocess, sys, tempfile, types

HERE = pathlib.Path(__file__).resolve().parent
RESULTS = []

def case(name, fn):
    try:
        fn()
        RESULTS.append((name, True, ""))
        print(f"PASS {name}")
    except Exception as e:
        RESULTS.append((name, False, repr(e)))
        print(f"FAIL {name}: {e!r}")

def load_orchestrator():
    # stub credential import so the snapshot imports offline
    stub = types.ModuleType("dynamic_credentials")
    stub.add_surrogate_to_request = lambda *a, **k: None
    stub.read_json_response = lambda r: {}
    pkg = types.ModuleType("dynamic_credentials_pkg")
    sys.modules["dynamic_credentials"] = stub
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="cue-rev14-"))
    shutil.copy(HERE / "cue_batch4_orchestrator_snapshot.py", tmp / "orchestrator.py")
    (tmp / "vps_helper.py").write_text("# offline fixture placeholder\n")
    spec = importlib.util.spec_from_file_location("orch_rev14", tmp / "orchestrator.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def load_helper():
    spec = importlib.util.spec_from_file_location(
        "helper_rev14", HERE / "cue_batch4_vps_helper_snapshot.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

orch = load_orchestrator()
helper = load_helper()

COUNTS = {"tasks": 10, "dispatches": 5, "turns": 6, "delivered": 5,
          "succeeded": 10, "unknown": 0, "in_flight": 0, "alembic": "005"}

def make_ledger(n_done):
    idxs = list(range(3, 3 + n_done))
    tasks = []
    for i in idxs:
        tasks.append({
            "index": i, "wave": orch.WAVE_OF_INDEX[i], "ticket": orch.FIXED_TICKETS[i],
            "title": orch.TASKS[i - 1][0], "reconciliation_pass": True,
            "reconciliation_problems": [], "parent": f"parent{i}", "child": f"child{i}",
            "provider_ref": f"ref{i}",
            "confirmation": {"task_index": i, "wave": orch.WAVE_OF_INDEX[i],
                             "ticket": orch.FIXED_TICKETS[i]},
        })
    waves = []
    for w in ([2] if n_done == 2 else [2, 3]):
        waves.append({"wave": w, "wave_pass": True, "problems": [],
                      "counts_before": dict(COUNTS), "credits_before": 5000,
                      "baseline_after": {"counts": dict(COUNTS)},
                      "credits_after": {"total": 4900}, "global_delta": {"tasks": 4}})
    return {"batch": orch.BATCH_ID, "ledger_schema": orch.LEDGER_SCHEMA,
            "authorization": "user 2026-12-12 02:44 CST relayed",
            "stop": None, "tasks": tasks, "waves": waves,
            "credits_segment_start": 5100,
            "baseline": {"counts": dict(COUNTS),
                         "containers": {f"c{k}": {"restart_count": 0} for k in range(6)}},
            "backup": {"path": "/root/x.dump", "bytes": 12345,
                       "sha256": "a" * 64, "pg_restore_list_exit": 0}}

def expect_refuse(name, mutate, n=2):
    def fn():
        led = make_ledger(n)
        mutate(led)
        try:
            orch.validate_resume_ledger(led)
        except ValueError:
            return
        raise AssertionError("ledger was accepted, expected refusal")
    case(name, fn)

# --- 1. resume guard ---
case("resume_valid_prefix_3_4", lambda: (_ for _ in ()).throw(AssertionError())
     if orch.validate_resume_ledger(make_ledger(2))[0] != 2 else None)
case("resume_valid_prefix_3_4_5_6", lambda: (_ for _ in ()).throw(AssertionError())
     if orch.validate_resume_ledger(make_ledger(4))[0] != 4 else None)
expect_refuse("resume_refuse_out_of_order_index", lambda l: l["tasks"].reverse())
expect_refuse("resume_refuse_duplicate_index", lambda l: l["tasks"][1].update(index=3))
expect_refuse("resume_refuse_wrong_ticket", lambda l: l["tasks"][0].update(ticket="AMOS-OPS-20261212-00000000"))
expect_refuse("resume_refuse_wrong_batch", lambda l: l.update(batch="cue-expansion-batch3"))
expect_refuse("resume_refuse_unknown_schema", lambda l: l.update(ledger_schema="v1"))
expect_refuse("resume_refuse_missing_schema", lambda l: l.pop("ledger_schema"))
expect_refuse("resume_refuse_wave_record_missing", lambda l: l.update(waves=[]))
expect_refuse("resume_refuse_wave_list_mismatch", lambda l: l["waves"][0].update(wave=3))
expect_refuse("resume_refuse_task_wave_mismatch", lambda l: l["tasks"][0].update(wave=3))
expect_refuse("resume_refuse_wave_pass_false", lambda l: l["waves"][0].update(wave_pass=False))
expect_refuse("resume_refuse_baseline_after_missing", lambda l: l["waves"][0].pop("baseline_after"))
expect_refuse("resume_refuse_credits_after_missing", lambda l: l["waves"][0].pop("credits_after"))
expect_refuse("resume_refuse_counts_anchor_missing", lambda l: l["waves"][0]["baseline_after"]["counts"].pop("unknown"))
expect_refuse("resume_refuse_backup_missing", lambda l: l.pop("backup"))
expect_refuse("resume_refuse_stop_set", lambda l: l.update(stop={"reason": "x"}))
expect_refuse("resume_refuse_partial_one", lambda l: (l.update(tasks=l["tasks"][:1]), l.update(waves=[])))
expect_refuse("resume_refuse_unreconciled", lambda l: l["tasks"][1].update(reconciliation_pass=False))
expect_refuse("resume_refuse_confirmation_mismatch", lambda l: l["tasks"][0]["confirmation"].update(ticket="x"))
expect_refuse("resume_refuse_duplicate_provider_ref", lambda l: l["tasks"][1].update(provider_ref="ref3"))
expect_refuse("resume_refuse_title_mismatch", lambda l: l["tasks"][0].update(title="other"))
def complete6():
    led = make_ledger(4)
    for i in (7, 8):
        t = copy.deepcopy(led["tasks"][0])
        t.update(index=i, wave=4, ticket=orch.FIXED_TICKETS[i], title=orch.TASKS[i - 1][0],
                 parent=f"parent{i}", child=f"child{i}", provider_ref=f"ref{i}",
                 confirmation={"task_index": i, "wave": 4, "ticket": orch.FIXED_TICKETS[i]})
        led["tasks"].append(t)
    w = copy.deepcopy(led["waves"][0]); w["wave"] = 4; led["waves"].append(w)
    try:
        orch.validate_resume_ledger(led)
    except ValueError:
        return
    raise AssertionError("complete-6 ledger accepted")
case("resume_refuse_complete_6", complete6)

# --- 2. helper SQL binding / format rejection ---
RID = "1217f283-6271-4323-b372-0679c6300f99"
case("helper_accept_uuid_request_id", lambda: helper.validate_request_id(RID))
for name, bad in [("quote_injection", RID + "' OR '1'='1"),
                  ("semicolon_drop", RID + "; DROP TABLE adapter_turns"),
                  ("empty", ""), ("none", None), ("spaces", " " + RID),
                  ("backslash", RID + "\\"), ("not_uuid", "request-123"),
                  ("comment", RID + "--")]:
    def make(bad=bad):
        try:
            helper.validate_request_id(bad)
        except SystemExit:
            return
        raise AssertionError(f"accepted bad request_id {bad!r}")
    case(f"helper_reject_request_id_{name}", make)

def binding_capture():
    calls = []
    class FakeOut:
        returncode = 0; stdout = "1\n"; stderr = ""
    orig = helper.subprocess.run
    helper.subprocess.run = lambda argv, **kw: (calls.append((argv, kw)), FakeOut())[1]
    try:
        rows = helper.psql("SELECT count(*) FROM adapter_turns WHERE detail->>'request_id'=:'rid'",
                           {"rid": RID})
    finally:
        helper.subprocess.run = orig
    assert rows == ["1"], rows
    argv, kw = calls[0]
    assert ":'rid'" in kw["input"], kw["input"]
    assert RID not in kw["input"], "value leaked into SQL text"
    assert f"rid={RID}" in argv, argv
case("helper_psql_value_bound_not_in_sql_text", binding_capture)

def malicious_never_reaches_subprocess():
    calls = []
    orig = helper.subprocess.run
    helper.subprocess.run = lambda *a, **kw: calls.append(a)
    try:
        try:
            helper.validate_request_id("x' OR '1'='1")
            raise AssertionError("accepted")
        except SystemExit:
            pass
    finally:
        helper.subprocess.run = orig
    assert calls == [], calls
case("helper_malicious_request_id_rejected_before_query", malicious_never_reaches_subprocess)

# --- 3. request_id reconciliation negative controls ---
SCAN_OK = {"last_has_more": False, "unique_event_ids": 4, "total_events": 4}
def ch_ok():
    return {"turn_request_ids": [f"delivered|{RID}"],
            "submitted_request_ids": [f"{RID}|ref3"],
            "global_request_id_counts": {RID: 1}}
case("rid_positive_passes", lambda: (_ for _ in ()).throw(AssertionError(orch.request_id_problems(ch_ok(), "ref3", SCAN_OK)))
     if orch.request_id_problems(ch_ok(), "ref3", SCAN_OK) else None)
def expect_problem(name, mutate, scan=SCAN_OK, ref="ref3"):
    def fn():
        ch = ch_ok(); mutate(ch)
        probs = orch.request_id_problems(ch, ref, scan)
        assert probs, "expected problems, got none"
    case(name, fn)
expect_problem("rid_submitted_differs_from_delivered",
               lambda c: c.update(submitted_request_ids=[f"68ab2033-2341-4942-ae8f-e609156c978c|ref3"]))
expect_problem("rid_submitted_provider_ref_mismatch",
               lambda c: c.update(submitted_request_ids=[f"{RID}|otherref"]))
expect_problem("rid_global_duplicate",
               lambda c: c.update(global_request_id_counts={RID: 2}))
expect_problem("rid_global_count_missing",
               lambda c: c.update(global_request_id_counts={}))
expect_problem("rid_delivered_missing", lambda c: c.update(turn_request_ids=[]))
expect_problem("rid_delivered_empty", lambda c: c.update(turn_request_ids=["delivered|"]))
expect_problem("rid_delivered_multiple",
               lambda c: c.update(turn_request_ids=[f"delivered|{RID}", f"delivered|{RID}"]))
expect_problem("rid_submitted_missing", lambda c: c.update(submitted_request_ids=[]))
expect_problem("rid_submitted_empty", lambda c: c.update(submitted_request_ids=["|ref3"]))
expect_problem("rid_submitted_multiple",
               lambda c: c.update(submitted_request_ids=[f"{RID}|ref3", f"{RID}|ref3"]))
expect_problem("rid_scan_incomplete_pagination", lambda c: None,
               scan={"last_has_more": True, "unique_event_ids": 40, "total_events": 40})
expect_problem("rid_scan_duplicate_event_ids", lambda c: None,
               scan={"last_has_more": False, "unique_event_ids": 3, "total_events": 4})
expect_problem("rid_scan_missing", lambda c: None, scan=None)

# provider_scan pagination fail-closed via monkeypatched manus()
def scan_case(name, pages, expect_raise):
    def fn():
        seq = list(pages)
        orig = orch.manus
        orch.manus = lambda q: seq.pop(0) if seq else (200, {"task": {"status": "stopped"}})
        try:
            out = orch.provider_scan("ref3", "TICKET-X")
        except RuntimeError:
            assert expect_raise, "unexpected raise"
            return
        finally:
            orch.manus = orig
        assert not expect_raise, f"expected raise, got {out}"
    case(name, fn)
scan_case("scan_40_pages_still_has_cursor_raises",
          [(200, {"messages": [{"id": f"m{i}", "type": "x"}], "next_cursor": f"c{i}"}) for i in range(40)], True)
scan_case("scan_duplicate_event_id_raises",
          [(200, {"messages": [{"id": "m1", "type": "x"}, {"id": "m1", "type": "y"}], "next_cursor": None})], True)
scan_case("scan_normal_two_pages_ok",
          [(200, {"messages": [{"id": "m1", "type": "user_message"}], "next_cursor": "c1"}),
           (200, {"messages": [{"id": "m2", "type": "assistant_message"}], "next_cursor": None})], False)

def main_refuses_bad_ledger_no_fresh_fallback():
    import json as _json
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="cue-rev14-main-"))
    shutil.copy(HERE / "cue_batch4_orchestrator_snapshot.py", tmp / "orchestrator.py")
    (tmp / "vps_helper.py").write_text("# offline fixture placeholder\n")
    bad = make_ledger(2); bad["tasks"][0]["ticket"] = "AMOS-OPS-20261212-00000000"
    (tmp / "ledger.json").write_text(_json.dumps(bad))
    # stub credential module on PYTHONPATH so import succeeds offline
    (tmp / "dynamic_credentials.py").write_text(
        "def add_surrogate_to_request(*a, **k): pass\ndef read_json_response(r): return {}\n")
    env = dict(__import__("os").environ, PYTHONPATH=str(tmp))
    p = subprocess.run([sys.executable, str(tmp / "orchestrator.py")],
                       capture_output=True, text=True, timeout=60, env=env)
    assert p.returncode == 2, (p.returncode, p.stdout, p.stderr)
    assert "REFUSE" in p.stdout and "no fresh fallback" in p.stdout, p.stdout
case("main_bad_ledger_refuses_no_fresh_fallback", main_refuses_bad_ledger_no_fresh_fallback)

failed = [r for r in RESULTS if not r[1]]
print(f"SUMMARY {len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
sys.exit(1 if failed else 0)
