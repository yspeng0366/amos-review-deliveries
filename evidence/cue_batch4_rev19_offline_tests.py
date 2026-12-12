#!/usr/bin/env python3
"""Rev19 offline negative-control tests for Cue batch4 remaining-6 plan.

Runnable from the delivery repo:  python3 evidence/cue_batch4_rev19_offline_tests.py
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
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="cue-rev19-"))
    shutil.copy(HERE / "cue_batch4_orchestrator_snapshot.py", tmp / "orchestrator.py")
    (tmp / "vps_helper.py").write_text("# offline fixture placeholder\n")
    spec = importlib.util.spec_from_file_location("orch_rev19", tmp / "orchestrator.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def load_helper():
    spec = importlib.util.spec_from_file_location(
        "helper_rev19", HERE / "cue_batch4_vps_helper_snapshot.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

orch = load_orchestrator()
helper = load_helper()

# Realistic anchor snapshot shape (batch4 wave1 ledger magnitudes): each wave
# adds tasks+4/dispatches+2/turns+3(=delivered 2+deferred 1)/delivered+2/succeeded+4, credits drop 100.
COUNTS = {"tasks": 40, "dispatches": 18, "turns": 24, "delivered": 15,
          "succeeded": 34, "unknown": 0, "in_flight": 0, "alembic": "005"}
def counts_after(c):
    d = dict(c)
    for k, v in {"tasks": 4, "dispatches": 2, "turns": 3, "delivered": 2, "succeeded": 4}.items():
        d[k] += v
    return d
def scan_ok(ref, ticket):
    return {"provider_ref": ref, "ticket": ticket, "pages": 1,
            "total_events": 4, "unique_event_ids": 4, "last_has_more": False,
            "marker_events": [
                {"id": f"{ref}-u", "type": "user_message", "sha256": "b" * 64},
                {"id": f"{ref}-a", "type": "assistant_message", "sha256": "c" * 64}],
            "user_count": 1, "assistant_count": 1,
            "task_detail_http": 200, "task_status": "stopped"}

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
            "provider_scan_final": scan_ok(f"ref{i}", orch.FIXED_TICKETS[i]),
            "delivered_turns": 1,
            "deferred_turns": 1 if i % 2 == 1 else 0,
            "defer_events": ([{"event_id": f"evt-defer-{i}-0001",
                               "event_type": "dispatch_deferred_conversation_busy",
                               "task_index": i, "ticket": orch.FIXED_TICKETS[i],
                               "child": f"child{i}", "provider_ref": f"ref{i}",
                               "agent_id": "cue", "turn_id": f"{i:032x}",
                               "created_at": "2026-12-12T01:40:00+00:00"}]
                             if i % 2 == 1 else []),
        })
    waves = []
    cur, cred = dict(COUNTS), 5100
    for w in ([2] if n_done == 2 else [2, 3]):
        after = counts_after(cur)
        waves.append({"wave": w, "wave_pass": True, "problems": [],
                      "counts_before": dict(cur), "credits_before": cred,
                      "baseline_after": {"counts": dict(after), "health": [200, "ok"],
                                         "ready": [200, "ready"],
                                         "cue": {"status": "healthy", "revision": 6},
                                         "containers": {f"c{k}": {"restart_count": 0} for k in range(6)}},
                      "credits_after": {"http": 200, "total": cred - 100},
                      "global_delta": {"tasks": 4, "dispatches": 2, "turns": 3,
                                       "delivered": 2, "succeeded": 4,
                                       "unknown": 0, "in_flight": 0}})
        cur, cred = after, cred - 100
    return {"batch": orch.BATCH_ID, "ledger_schema": orch.LEDGER_SCHEMA,
            "authorization": "user 2026-12-12 02:44 CST relayed",
            "stop": None, "tasks": tasks, "waves": waves,
            "credits_segment_start": 5100,
            "baseline": {"counts": dict(COUNTS), "health": [200, "ok"],
                         "ready": [200, "ready"],
                         "cue": {"status": "healthy", "revision": 6},
                         "containers": {f"c{k}": {"restart_count": 0} for k in range(6)}},
            "backup": {"path": "/root/amos-backups/amos-db-cue-batch4-20261212T010203Z.dump",
                       "bytes": 75528, "mode": "0o600",
                       "sha256": "a" * 64, "pg_restore_list_exit": 0,
                       "toc_entries_line": ";     TOC Entries: 45",
                       "table_data_entries": 11,
                       "at_utc": "2026-12-12T01:02:03+00:00"}}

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
TICKET3 = orch.FIXED_TICKETS[3]
SCAN_OK = scan_ok("ref3", TICKET3)
def ch_ok():
    return {"turn_request_ids": [f"delivered|{RID}"],
            "submitted_request_ids": [f"{RID}|ref3"],
            "global_request_id_counts": {RID: 1}}
case("rid_positive_passes", lambda: (_ for _ in ()).throw(AssertionError(orch.request_id_problems(ch_ok(), "ref3", SCAN_OK, TICKET3)))
     if orch.request_id_problems(ch_ok(), "ref3", SCAN_OK, TICKET3) else None)
def expect_problem(name, mutate, scan=SCAN_OK, ref="ref3"):
    def fn():
        ch = ch_ok(); mutate(ch)
        probs = orch.request_id_problems(ch, ref, scan, TICKET3)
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
def scan_mut(**kw):
    d = copy.deepcopy(SCAN_OK); d.update(kw); return d
expect_problem("rid_scan_incomplete_pagination", lambda c: None,
               scan=scan_mut(last_has_more=True, unique_event_ids=40, total_events=40))
expect_problem("rid_scan_duplicate_event_ids", lambda c: None,
               scan=scan_mut(unique_event_ids=3))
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
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="cue-rev19-main-"))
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


# --- 4. provider-route binding negative controls (CUE-R14-1) ---
# Each exercises the actual reconciliation predicate request_id_problems.
expect_problem("prov_wrong_provider_ref", lambda c: None, scan=scan_mut(provider_ref="otherref"))
expect_problem("prov_wrong_ticket", lambda c: None, scan=scan_mut(ticket=orch.FIXED_TICKETS[4]))
expect_problem("prov_task_detail_404", lambda c: None, scan=scan_mut(task_detail_http=404, task_status=None))
expect_problem("prov_task_detail_500", lambda c: None, scan=scan_mut(task_detail_http=500))
expect_problem("prov_task_status_nonterminal", lambda c: None, scan=scan_mut(task_status="running"))
expect_problem("prov_task_status_missing", lambda c: None, scan=scan_mut(task_status=None))
expect_problem("prov_task_status_unverified_terminal", lambda c: None, scan=scan_mut(task_status="completed"))
expect_problem("prov_empty_marker_events", lambda c: None,
               scan=scan_mut(marker_events=[], user_count=0, assistant_count=0))
expect_problem("prov_missing_user_marker", lambda c: None,
               scan=scan_mut(marker_events=[SCAN_OK["marker_events"][1]], user_count=0))
expect_problem("prov_missing_assistant_marker", lambda c: None,
               scan=scan_mut(marker_events=[SCAN_OK["marker_events"][0]], assistant_count=0))
expect_problem("prov_duplicate_user_marker", lambda c: None,
               scan=scan_mut(marker_events=SCAN_OK["marker_events"] + [{"id": "x2", "type": "user_message", "sha256": "d" * 64}], user_count=2))
expect_problem("prov_marker_count_field_lies", lambda c: None, scan=scan_mut(user_count=0))
expect_problem("prov_marker_id_duplicate", lambda c: None,
               scan=scan_mut(marker_events=[SCAN_OK["marker_events"][0],
                                            dict(SCAN_OK["marker_events"][1], id=SCAN_OK["marker_events"][0]["id"])]))
expect_problem("prov_marker_sha_invalid", lambda c: None,
               scan=scan_mut(marker_events=[dict(SCAN_OK["marker_events"][0], sha256="zz"),
                                            SCAN_OK["marker_events"][1]]))
expect_problem("prov_empty_scan_object", lambda c: None, scan={})
expect_problem("prov_pagination_only_scan_rev14_fixture", lambda c: None,
               scan={"last_has_more": False, "unique_event_ids": 4, "total_events": 4})
expect_problem("prov_total_events_too_small", lambda c: None,
               scan=scan_mut(total_events=1, unique_event_ids=1))
expect_problem("prov_last_has_more_missing", lambda c: None,
               scan={k: v for k, v in SCAN_OK.items() if k != "last_has_more"})

# --- 5. resume anchor semantic mutations on realistic snapshot (CUE-R14-2) ---
expect_refuse("anchor_global_delta_wrong_value",
              lambda l: l["waves"][0]["global_delta"].update(tasks=3), n=4)
expect_refuse("anchor_global_delta_contradicts_counts",
              lambda l: l["waves"][0]["baseline_after"]["counts"].update(tasks=99), n=4)
expect_refuse("anchor_global_delta_missing_key",
              lambda l: l["waves"][0]["global_delta"].pop("turns"), n=4)
expect_refuse("anchor_global_delta_extra_key",
              lambda l: l["waves"][0]["global_delta"].update(bogus=1), n=4)
expect_refuse("anchor_turns_delta_too_small",
              lambda l: (l["waves"][0]["global_delta"].update(turns=1),
                         l["waves"][0]["baseline_after"]["counts"].update(turns=l["waves"][0]["counts_before"]["turns"] + 1),
                         l["waves"][1].update(counts_before=dict(l["waves"][0]["baseline_after"]["counts"]))), n=4)
expect_refuse("anchor_counts_continuity_break_wave3",
              lambda l: l["waves"][1]["counts_before"].update(tasks=41), n=4)
expect_refuse("anchor_counts_before_not_baseline",
              lambda l: l["waves"][0]["counts_before"].update(tasks=41), n=4)
expect_refuse("anchor_alembic_changed",
              lambda l: l["waves"][0]["baseline_after"]["counts"].update(alembic="006"), n=4)
expect_refuse("anchor_credits_increase_in_wave",
              lambda l: l["waves"][0].update(credits_after={"http": 200, "total": 5200}), n=4)
expect_refuse("anchor_credits_drop_over_200",
              lambda l: l["waves"][0].update(credits_after={"http": 200, "total": 4800}), n=4)
expect_refuse("anchor_credits_continuity_break",
              lambda l: l["waves"][1].update(credits_before=4999), n=4)
expect_refuse("anchor_credits_before_not_segment_start",
              lambda l: l["waves"][0].update(credits_before=5099), n=4)
expect_refuse("anchor_credits_after_http_not_200",
              lambda l: l["waves"][0]["credits_after"].update(http=500), n=4)
expect_refuse("anchor_credits_below_floor",
              lambda l: (l.update(credits_segment_start=1200),
                         l["waves"][0].update(credits_before=1200, credits_after={"http": 200, "total": 1100}),
                         l["waves"][1].update(credits_before=1100, credits_after={"http": 200, "total": 900})), n=4)
expect_refuse("anchor_cumulative_negative_drop",
              lambda l: l.update(credits_segment_start=4000), n=4)
expect_refuse("anchor_backup_path_wrong",
              lambda l: l["backup"].update(path="/tmp/x.dump"), n=4)
expect_refuse("anchor_backup_mode_wrong",
              lambda l: l["backup"].update(mode="0o644"), n=4)
expect_refuse("anchor_backup_mode_missing",
              lambda l: l["backup"].pop("mode"), n=4)
expect_refuse("anchor_backup_toc_zero",
              lambda l: l["backup"].update(toc_entries_line=";     TOC Entries: 0"), n=4)
expect_refuse("anchor_backup_table_data_zero",
              lambda l: l["backup"].update(table_data_entries=0), n=4)
expect_refuse("anchor_baseline_health_abnormal",
              lambda l: l["baseline"].update(health=[500, "err"]), n=4)
expect_refuse("anchor_baseline_cue_revision_wrong",
              lambda l: l["baseline"]["cue"].update(revision=5), n=4)
expect_refuse("anchor_baseline_after_restart_changed",
              lambda l: l["waves"][0]["baseline_after"]["containers"]["c0"].update(restart_count=1), n=4)
expect_refuse("anchor_task_scan_wrong_ref",
              lambda l: l["tasks"][0]["provider_scan_final"].update(provider_ref="other"), n=4)
expect_refuse("anchor_task_scan_empty_markers",
              lambda l: l["tasks"][1]["provider_scan_final"].update(marker_events=[], user_count=0, assistant_count=0), n=4)
expect_refuse("anchor_task_scan_missing",
              lambda l: l["tasks"][0].pop("provider_scan_final"), n=4)

# --- 6. turns anchor binds deferred evidence (CUE-R15-1) ---
def _turns4_no_deferred(l):
    # self-consistent turns_delta=4 anchors, deferred evidence unchanged (sum=1)
    l["waves"][0]["global_delta"].update(turns=4)
    l["waves"][0]["baseline_after"]["counts"].update(turns=l["waves"][0]["counts_before"]["turns"] + 4)
    l["waves"][1].update(counts_before=dict(l["waves"][0]["baseline_after"]["counts"]))
    l["waves"][1]["baseline_after"]["counts"].update(turns=l["waves"][1]["counts_before"]["turns"] + 3)
expect_refuse("turns_delta_gt2_no_matching_deferred", _turns4_no_deferred, n=4)
expect_refuse("turns_deferred_evidence_removed",
              lambda l: l["tasks"][0].update(deferred_turns=0, defer_events=[]), n=4)
expect_refuse("turns_defer_events_missing",
              lambda l: l["tasks"][0].pop("defer_events"), n=4)
expect_refuse("turns_defer_events_count_mismatch",
              lambda l: l["tasks"][0].update(defer_events=[]), n=4)
expect_refuse("turns_defer_event_wrong_kind",
              lambda l: l["tasks"][0].update(defer_events=["submitted|x"]), n=4)
expect_refuse("turns_deferred_negative",
              lambda l: l["tasks"][1].update(deferred_turns=-1), n=4)
expect_refuse("turns_deferred_bool",
              lambda l: l["tasks"][1].update(deferred_turns=True), n=4)
expect_refuse("turns_deferred_missing_field",
              lambda l: l["tasks"][0].pop("deferred_turns"), n=4)
expect_refuse("turns_delivered_not_one",
              lambda l: l["tasks"][0].update(delivered_turns=2), n=4)
expect_refuse("turns_delivered_missing",
              lambda l: l["tasks"][0].pop("delivered_turns"), n=4)
def _turns2_no_deferred_ok():
    led = make_ledger(2)
    led["tasks"][0].update(deferred_turns=0, defer_events=[])
    led["waves"][0]["global_delta"].update(turns=2)
    led["waves"][0]["baseline_after"]["counts"].update(turns=led["waves"][0]["counts_before"]["turns"] + 2)
    orch.validate_resume_ledger(led)
case("turns_delta2_no_deferred_accepted", _turns2_no_deferred_ok)
def _turns4_with_deferred_ok():
    led = make_ledger(2)
    led["tasks"][1].update(deferred_turns=1, defer_events=[{"event_id": "evt-defer-4-0001",
        "event_type": "dispatch_deferred_conversation_busy", "task_index": 4,
        "ticket": orch.FIXED_TICKETS[4], "child": "child4", "provider_ref": "ref4",
        "agent_id": "cue", "turn_id": f"{4:032x}", "created_at": "2026-12-12T01:41:00+00:00"}])
    led["waves"][0]["global_delta"].update(turns=4)
    led["waves"][0]["baseline_after"]["counts"].update(turns=led["waves"][0]["counts_before"]["turns"] + 4)
    orch.validate_resume_ledger(led)
case("turns_delta4_with_deferred_evidence_accepted", _turns4_with_deferred_ok)

# --- 7. structured defer-event evidence (CUE-R16-1) ---
def _ev(l, **kw):
    e = dict(l["tasks"][0]["defer_events"][0]); e.update(kw)
    l["tasks"][0].update(defer_events=[e])
expect_refuse("defer_prefix_only_string",
              lambda l: l["tasks"][0].update(defer_events=["dispatch_deferred_conversation_busy|fixture"]), n=4)
expect_refuse("defer_duplicate_event_id_across_tasks",
              lambda l: l["tasks"][2]["defer_events"][0].update(
                  event_id=l["tasks"][0]["defer_events"][0]["event_id"]), n=4)
expect_refuse("defer_duplicate_record_within_task",
              lambda l: l["tasks"][0].update(deferred_turns=2,
                  defer_events=l["tasks"][0]["defer_events"] * 2), n=4)
expect_refuse("defer_event_wrong_task_index", lambda l: _ev(l, task_index=4), n=4)
expect_refuse("defer_event_wrong_ticket", lambda l: _ev(l, ticket=orch.FIXED_TICKETS[4]), n=4)
expect_refuse("defer_event_wrong_child", lambda l: _ev(l, child="childX"), n=4)
expect_refuse("defer_event_wrong_provider_ref", lambda l: _ev(l, provider_ref="refX"), n=4)
expect_refuse("defer_event_wrong_type", lambda l: _ev(l, event_type="submitted"), n=4)
expect_refuse("defer_event_bad_id", lambda l: _ev(l, event_id="x"), n=4)
expect_refuse("defer_event_missing_field",
              lambda l: l["tasks"][0]["defer_events"][0].pop("event_id"), n=4)
expect_refuse("defer_event_extra_field", lambda l: _ev(l, extra="y"), n=4)
expect_refuse("defer_turn_id_not_pk", lambda l: _ev(l, turn_id="cue|ref3|deferred"), n=4)
expect_refuse("defer_turn_id_uppercase", lambda l: _ev(l, turn_id="A" * 32), n=4)
expect_refuse("defer_duplicate_turn_id_across_tasks",
              lambda l: l["tasks"][2]["defer_events"][0].update(
                  turn_id=l["tasks"][0]["defer_events"][0]["turn_id"]), n=4)
expect_refuse("defer_agent_id_empty", lambda l: _ev(l, agent_id=""), n=4)
expect_refuse("defer_event_bad_created_at", lambda l: _ev(l, created_at="not-a-time"), n=4)
expect_refuse("turns_delivered_bool",
              lambda l: l["tasks"][0].update(delivered_turns=True), n=4)
TID3 = f"{3:032x}"
def _ch(idx, tids, rows):
    return {"child": f"child{idx}",
            "turns": [f"{t}|cue|ref{idx}|deferred" for t in tids]
                     + [f"{99:032x}|cue|ref{idx}|delivered"],
            "defer_event_rows": rows}
def _row(eid, tid, agent="cue"):
    return f"{eid}|dispatch_deferred_conversation_busy|2026-12-12T01:40:00+00:00|{tid}|{agent}"
def _build_records_ok():
    ch = _ch(3, [TID3], [_row("evt-defer-3-0001", TID3)])
    recs, probs, deferred = orch.build_defer_event_records(
        ch, 3, orch.FIXED_TICKETS[3], "child3", "ref3", set(), set())
    assert probs == [] and len(recs) == 1 and recs[0]["turn_id"] == TID3, (recs, probs)
case("defer_build_records_fresh_path", _build_records_ok)
def _build_records_forged():
    ch = _ch(3, [TID3], ["dispatch_deferred_conversation_busy|fixture"])
    recs, probs, deferred = orch.build_defer_event_records(
        ch, 3, orch.FIXED_TICKETS[3], "child3", "ref3", set(), set())
    assert probs, "forged prefix-only row accepted"
case("defer_build_records_forged_row_rejected", _build_records_forged)

# --- 8. stable turn identity + fresh ledger-global uniqueness (CUE-R17-1/2) ---
def _multi_deferred_same_agent_provider():
    # two deferred turns, same agent/provider_ref/status: distinct PKs bind
    # distinctly; event rows shuffled vs turn order must not matter
    t1, t2 = f"{31:032x}", f"{32:032x}"
    ch = _ch(3, [t1, t2], [_row("evt-defer-3-0002", t2), _row("evt-defer-3-0001", t1)])
    recs, probs, deferred = orch.build_defer_event_records(
        ch, 3, orch.FIXED_TICKETS[3], "child3", "ref3", set(), set())
    assert probs == [] and {r["turn_id"] for r in recs} == {t1, t2}, (recs, probs)
    by_eid = {r["event_id"]: r["turn_id"] for r in recs}
    assert by_eid == {"evt-defer-3-0001": t1, "evt-defer-3-0002": t2}, by_eid
case("defer_multi_same_agent_provider_shuffled_binding", _multi_deferred_same_agent_provider)
def _legacy_event_no_turn_id():
    ch = _ch(3, [TID3], [_row("evt-defer-3-0001", "")])
    recs, probs, _ = orch.build_defer_event_records(
        ch, 3, orch.FIXED_TICKETS[3], "child3", "ref3", set(), set())
    assert any("missing detail.turn_id" in p for p in probs), probs
case("defer_legacy_event_missing_turn_id_fail_closed", _legacy_event_no_turn_id)
def _event_unknown_turn():
    ch = _ch(3, [TID3], [_row("evt-defer-3-0001", f"{77:032x}")])
    recs, probs, _ = orch.build_defer_event_records(
        ch, 3, orch.FIXED_TICKETS[3], "child3", "ref3", set(), set())
    assert any("not a deferred turn" in p for p in probs), probs
case("defer_event_unknown_turn_id_rejected", _event_unknown_turn)
def _event_agent_mismatch():
    ch = _ch(3, [TID3], [_row("evt-defer-3-0001", TID3, agent="other")])
    recs, probs, _ = orch.build_defer_event_records(
        ch, 3, orch.FIXED_TICKETS[3], "child3", "ref3", set(), set())
    assert any("detail.agent_id" in p for p in probs), probs
case("defer_event_agent_mismatch_rejected", _event_agent_mismatch)
def _fresh_cross_task_dup_event_id():
    # fresh-path integration: shared sets across children (as run_waves does);
    # second child reusing an event_id must produce problems -> wave fails,
    # later waves never run (run_waves stops on reconciliation problems)
    seen_ids, seen_turns = set(), set()
    ch3 = _ch(3, [TID3], [_row("evt-shared-0001", TID3)])
    _, p3, _ = orch.build_defer_event_records(
        ch3, 3, orch.FIXED_TICKETS[3], "child3", "ref3", seen_ids, seen_turns)
    assert p3 == [], p3
    t4 = f"{4:032x}"
    ch4 = _ch(4, [t4], [_row("evt-shared-0001", t4)])
    _, p4, _ = orch.build_defer_event_records(
        ch4, 4, orch.FIXED_TICKETS[4], "child4", "ref4", seen_ids, seen_turns)
    assert any("event_id duplicate" in p for p in p4), p4
case("fresh_cross_task_duplicate_event_id_rejected", _fresh_cross_task_dup_event_id)
def _fresh_cross_task_dup_turn_id():
    seen_ids, seen_turns = set(), set()
    ch3 = _ch(3, [TID3], [_row("evt-defer-3-0001", TID3)])
    _, p3, _ = orch.build_defer_event_records(
        ch3, 3, orch.FIXED_TICKETS[3], "child3", "ref3", seen_ids, seen_turns)
    assert p3 == [], p3
    ch4 = _ch(4, [TID3], [_row("evt-defer-4-0001", TID3)])
    _, p4, _ = orch.build_defer_event_records(
        ch4, 4, orch.FIXED_TICKETS[4], "child4", "ref4", seen_ids, seen_turns)
    assert any("turn_id duplicate" in p for p in p4), p4
case("fresh_cross_task_duplicate_turn_id_rejected", _fresh_cross_task_dup_turn_id)
def _run_waves_shared_sets_wiring():
    src = (HERE / "cue_batch4_orchestrator_snapshot.py").read_text()
    assert "seen_event_ids, seen_turn_ids = set(), set()" in src
    assert src.count("seen_event_ids, seen_turn_ids)") >= 2  # seeded + passed to builder
    assert "set(), set())" not in src.split("def build_defer_event_records")[1].split("def validate_resume_ledger")[0]
case("fresh_run_waves_shared_seen_sets_wiring", _run_waves_shared_sets_wiring)
def _helper_exports_pk_and_correlation():
    src = (HERE / "cue_batch4_vps_helper_snapshot.py").read_text()
    assert "SELECT id,agent_id,coalesce(provider_ref,''),delivery_status FROM adapter_turns" in src
    assert "detail->>'turn_id'" in src and "detail->>'agent_id'" in src
case("helper_exports_turn_pk_and_event_correlation", _helper_exports_pk_and_correlation)


# --- Rev19 regression: fresh ledger schema initialization (CUE-R18-1) ---
def _fresh_initial_ledger_schema_is_v4():
    assert orch.LEDGER_SCHEMA == "cue-batch4-remaining6/v4"
    assert orch.ledger["ledger_schema"] == orch.LEDGER_SCHEMA, orch.ledger["ledger_schema"]
    assert orch.ledger["batch"] == orch.BATCH_ID
case("fresh_initial_ledger_schema_is_v4", _fresh_initial_ledger_schema_is_v4)
def _fresh_no_stale_schema_literal():
    src = (HERE / "cue_batch4_orchestrator_snapshot.py").read_text()
    assert "cue-batch4-remaining6/v3" not in src
    assert '"ledger_schema": LEDGER_SCHEMA' in src
case("fresh_no_stale_v3_schema_literal", _fresh_no_stale_schema_literal)
def _fresh_first_save_is_v4_and_reload_resume_ok():
    import json as _json
    # first save() of the fresh in-memory ledger (module HERE is a tmp dir)
    orch.save()
    saved = _json.loads((orch.HERE / "ledger.json").read_text())
    assert saved["ledger_schema"] == "cue-batch4-remaining6/v4", saved["ledger_schema"]
    # simulate interruption after wave2: fresh-saved ledger grown to a
    # reconciled [3,4] prefix WITHOUT touching ledger_schema, then
    # saved/reloaded and strict-resume-validated (must not schema-refuse)
    grown = dict(saved)
    fixture = make_ledger(2)
    fixture.pop("ledger_schema")
    grown.update(fixture)
    reloaded = _json.loads(_json.dumps(grown, ensure_ascii=False))
    assert reloaded["ledger_schema"] == orch.LEDGER_SCHEMA
    done_n = orch.validate_resume_ledger(reloaded)[0]
    assert done_n == 2, done_n
case("fresh_first_save_v4_reload_resume_ok", _fresh_first_save_is_v4_and_reload_resume_ok)
expect_refuse("resume_refuse_legacy_v3_schema",
              lambda l: l.update(ledger_schema="cue-batch4-remaining6/v3"))

failed = [r for r in RESULTS if not r[1]]
print(f"SUMMARY {len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
sys.exit(1 if failed else 0)
