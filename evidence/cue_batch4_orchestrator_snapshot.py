#!/usr/bin/env python3
"""Cue expansion batch2 orchestrator. Serial 4 tasks, stop conditions per plan S3,
three-way reconciliation per S4. Writes ledger.json + confirmations.md contemporaneously."""
import hashlib, json, secrets, subprocess, sys, time, urllib.request, urllib.error
from datetime import datetime, timezone, timedelta
from pathlib import Path

HERE = Path(__file__).parent
HELPER = (HERE / "vps_helper.py").read_text()
CST = timezone(timedelta(hours=8))
sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

def now_cst():
    return datetime.now(CST).isoformat(timespec="seconds")

def vps(cmd, arg=None):
    remote = f"python3 - {cmd} " + (json.dumps(json.dumps(arg)) if arg is not None else "")
    p = subprocess.run(["ssh", "-i", str(Path.home() / ".ssh/id_ed25519"), "-o", "IdentitiesOnly=yes",
                        "-o", "BatchMode=yes", "-o", "ConnectTimeout=20",
                        "root@96.44.177.20", remote],
                       input=HELPER, capture_output=True, text=True, timeout=300)
    if p.returncode != 0:
        raise RuntimeError(f"vps {cmd} failed rc={p.returncode}: {p.stderr[:800]}")
    return json.loads(p.stdout.strip().splitlines()[-1])

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        raise RuntimeError("redirect refused")

def manus(method):
    req = urllib.request.Request(f"https://api.manus.ai/v2/{method}", method="GET")
    add_surrogate_to_request(req, "custom.manus-api", allowed_hosts=["api.manus.ai"])
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=60) as r:
            return r.status, read_json_response(r)
    except urllib.error.HTTPError as e:
        return e.code, {}

def credits():
    st, out = manus("usage.availableCredits")
    if st != 200:
        raise RuntimeError(f"credits http {st}")
    # shape tolerance: find numeric total/free/refresh anywhere shallow
    def find(d, keys):
        if isinstance(d, dict):
            for k in keys:
                if k in d and isinstance(d[k], (int, float)):
                    return d[k]
            for v in d.values():
                r = find(v, keys)
                if r is not None:
                    return r
        return None
    return {"http": st, "total": find(out, ["total", "total_credits", "available", "balance"]),
            "free": find(out, ["free", "free_credits"]),
            "refresh": find(out, ["refresh", "refresh_credits"]),
            "raw_keys": sorted(out.keys()) if isinstance(out, dict) else None,
            "at_cst": now_cst()}

def provider_scan(provider_ref, ticket):
    """Full pagination, newest-first. Returns marker events + chain summary, no bodies."""
    cursor, pages, marker_events, total_events, seen = None, [], [], 0, set()
    for page in range(1, 41):
        q = f"task.listMessages?task_id={provider_ref}" + (f"&cursor={cursor}" if cursor else "")
        st, out = manus(q)
        if st != 200:
            raise RuntimeError(f"listMessages http {st} page {page}")
        msgs = out.get("messages") or []
        total_events += len(msgs)
        for m in msgs:
            seen.add(m.get("id"))
            blob = json.dumps(m, ensure_ascii=False)
            if ticket in blob:
                marker_events.append({"id": m.get("id"), "type": m.get("type"),
                                      "sha256": hashlib.sha256(blob.encode()).hexdigest()})
        nxt = out.get("next_cursor")
        pages.append({"page": page, "count": len(msgs),
                      "input_cursor_sha256": hashlib.sha256(cursor.encode()).hexdigest() if cursor else None,
                      "next_cursor_sha256": hashlib.sha256(nxt.encode()).hexdigest() if nxt else None,
                      "has_more": bool(nxt)})
        if not nxt:
            break
        if page == 40:
            raise RuntimeError("provider pagination incomplete: next_cursor after 40 pages")
        cursor = nxt
    st, detail = manus(f"task.detail?task_id={provider_ref}")
    task_obj = detail.get("task") or detail if isinstance(detail, dict) else {}
    if len(seen) != total_events:
        raise RuntimeError(f"provider event id duplication: {len(seen)} unique / {total_events} total")
    return {"provider_ref": provider_ref, "ticket": ticket, "pages": len(pages),
            "total_events": total_events, "unique_event_ids": len(seen),
            "last_has_more": pages[-1]["has_more"] if pages else None,
            "marker_events": marker_events,
            "user_count": sum(1 for e in marker_events if e["type"] == "user_message"),
            "assistant_count": sum(1 for e in marker_events if e["type"] == "assistant_message"),
            "task_detail_http": st,
            "task_status": task_obj.get("status") if isinstance(task_obj, dict) else None,
            "at_cst": now_cst()}

def save():
    (HERE / "ledger.json").write_text(json.dumps(ledger, ensure_ascii=False, indent=1))

def stop(reason):
    ledger["stop"] = {"reason": reason, "at_cst": now_cst()}
    save()
    print("STOP:", reason)
    return False

def check_baseline(b, ref_restarts=None, ref_revision=6):
    if b["health"] != [200, "ok"] or b["ready"] != [200, "ready"]:
        return f"health/ready abnormal {b['health']} {b['ready']}"
    if b["cue"].get("status") != "healthy" or b["cue"].get("revision") != ref_revision:
        return f"registry cue abnormal {b['cue']}"
    if len(b["containers"]) != 6:
        return f"containers {len(b['containers'])} != 6"
    restarts = {n: c["restart_count"] for n, c in b["containers"].items()}
    if ref_restarts is not None and restarts != ref_restarts:
        return f"restart counts changed {restarts} vs {ref_restarts}"
    if any(v != 0 for v in restarts.values()) and ref_restarts is None:
        return f"restart counts nonzero at baseline {restarts}"
    return None


TASKS = [
    ("并发租约冲突排查清单", "请列出并发派发时租约冲突的 5 个排查点（租约持有者、过期回收、重复领取、会话锁、终局合成），每项给出信号与动作，一句话一项。只输出清单本身，不要执行任何操作。"),
    ("恰好一次对账三路说明", "请写一段说明：恰好一次对账的三路证据（数据库路、全局增量路、provider 路）各核对什么，每路一句话。只输出说明本身，不要执行任何操作。"),
    ("unknown 自动续驱验收标准", "请列 unknown 状态自动续驱的 5 项验收标准（续驱触发、无重复派发、终局时限、事件链完整、零人工），每项一句话。只输出标准本身，不要执行任何操作。"),
    ("灰度扩围波次设计", "请写灰度扩围的波次设计：每波任务数、并发上限、波间对账门、停步条件、回滚点，共 5 条，每条一句话。只输出设计本身，不要执行任何操作。"),
    ("注册表健康巡检模板", "请写 agent 注册表健康巡检模板的 6 个栏目（状态、revision、能力验证、最近成功、失败计数、额度），每栏一句话说明判据。只输出模板本身，不要执行任何操作。"),
    ("事件链审计要点", "请列任务事件链审计的 5 个要点（顺序、租约周期、unknown 出现、终局合成、时间戳单调），每项一句话。只输出要点本身，不要执行任何操作。"),
    ("额度守护规则草稿", "请写额度守护规则草稿：批前基线、单任务扣费上限、批总上限、低额停步、异常对账，共 5 条，每条一句话。只输出草稿本身，不要执行任何操作。"),
    ("并发2验收报告栏目", "请写并发2验收报告的 6 个栏目（波次规模、重叠证据、零人工、对账结果、额度变化、限定口径），每栏一句话说明填什么。只输出栏目本身，不要执行任何操作。"),
]
WAVE = 2
FIXED_TICKETS = {3: "AMOS-OPS-20261212-4db0544d", 4: "AMOS-OPS-20261212-cd746276", 5: "AMOS-OPS-20261212-803110ee", 6: "AMOS-OPS-20261212-6b9752e9", 7: "AMOS-OPS-20261212-665df2bf", 8: "AMOS-OPS-20261212-3f1019e4"}

ledger = {"batch": "cue-expansion-batch4-20261212", "started_cst": now_cst(),
          "authorization": "user 2026-12-12 02:44 CST authorization relayed in review conversation (remaining 6, batch hard cap 8, PASS-then-dispatch)",
          "fix_status": "batch3 6/6 zero-manual PASS r1 (7071423); batch4 = 8 real tasks in 4 waves of concurrency 2 (both planned before either waited), zero-manual standard, manual coordinator/run FORBIDDEN, hard cap 8 no re-dispatch",
          "tasks": [], "waves": [], "stop": None}

def main():
    existing = HERE / "ledger.json"
    if existing.exists():
        prior = json.loads(existing.read_text())
        done = [t for t in prior.get("tasks", []) if t.get("reconciliation_pass")]
        # anti-redispatch guard: any prior ledger must resume exactly or refuse
        if prior.get("stop"):
            print("REFUSE: prior ledger has stop; no redispatch"); return False
        if len(done) >= 6:
            print("REFUSE: remaining-6 already complete; no redispatch"); return False
        if len(done) % WAVE != 0 or len(prior.get("tasks", [])) != len(done):
            print("REFUSE: partial ledger; no redispatch"); return False
        if done:
            if not prior.get("backup"):
                print("REFUSE: prior ledger without backup"); return False
            ledger.update(prior)
            base = ledger["baseline"]
            ref_restarts = {n: c["restart_count"] for n, c in base["containers"].items()}
            prev_counts = ledger["waves"][-1]["baseline_after"]["counts"]
            prev_credits = ledger["waves"][-1]["credits_after"]["total"]
            print(f"resume: {len(done)} task(s) reconciled, continuing at task{len(done)+3}")
            return run_waves(len(done) + 2, prev_counts, prev_credits, ref_restarts)
        if prior.get("tasks"):
            print("REFUSE: prior tasks without reconciliation; no redispatch"); return False
    base = vps("baseline")
    ledger["baseline"] = base
    cr = credits()
    ledger["credits_baseline"] = cr
    save()
    print("baseline counts", base["counts"], "cue", base["cue"], "credits", cr["total"], flush=True)
    err = check_baseline(base)
    if err:
        return stop("baseline: " + err)
    if base["counts"]["unknown"] != 0 or base["counts"]["in_flight"] != 0:
        return stop(f"baseline unknown/in_flight nonzero {base['counts']}")
    if cr["total"] is None or cr["total"] < 1000:
        return stop(f"credits baseline abnormal {cr}")
    ref_restarts = {n: c["restart_count"] for n, c in base["containers"].items()}
    bk = vps("backup")
    ledger["backup"] = bk
    save()
    print("backup", bk["path"], bk["bytes"], bk["sha256"][:16], bk["toc_entries_line"], flush=True)
    if bk["pg_restore_list_exit"] != 0 or bk["bytes"] <= 0:
        return stop("backup pg_restore --list failed")
    after_bk = vps("baseline")
    ledger["baseline_after_backup"] = after_bk
    save()
    if after_bk["counts"] != base["counts"]:
        return stop(f"counts changed during backup {base['counts']} -> {after_bk['counts']}")
    err = check_baseline(after_bk, ref_restarts)
    if err:
        return stop("after backup: " + err)
    ledger["credits_segment_start"] = cr["total"]
    save()
    return run_waves(2, base["counts"], cr["total"], ref_restarts)

def run_waves(start0, prev_counts, prev_credits, ref_restarts):
    for w0 in range(start0, len(TASKS), WAVE):
        wave_no = w0 // WAVE + 1
        wave = {"wave": wave_no, "counts_before": prev_counts, "credits_before": prev_credits,
                "overlap_samples": []}
        ledger["waves"].append(wave)
        recs = []
        # plan both tasks first (concurrency 2), then wait
        for idx in range(w0 + 1, w0 + WAVE + 1):
            title, objective_core = TASKS[idx - 1]
            ticket = FIXED_TICKETS[idx]
            objective = objective_core + f"工单号 {ticket}，请在末尾单独一行注明工单号。"
            conf = {"task_index": idx, "wave": wave_no, "title": title, "ticket": ticket,
                    "confirmed_by": "operator (MM subagent) under user authorization 2026-12-12 02:44 CST relayed in review conversation, remaining 6 tasks",
                    "confirmed_at_cst": now_cst(), "summary": objective_core,
                    "required_agents": ["cue"], "requester": "cue-expansion-batch4"}
            with open(HERE / "confirmations.md", "a") as f:
                f.write(f"- task{idx} wave{wave_no} {conf['confirmed_at_cst']} ticket={ticket} title={title} "
                        f"confirmer={conf['confirmed_by']} summary={objective_core}\n")
            rec = {"index": idx, "wave": wave_no, "title": title, "ticket": ticket,
                   "confirmation": conf, "manual_run_calls": []}
            ledger["tasks"].append(rec)
            recs.append(rec)
            save()
            plan = vps("plan", {"objective": objective, "required_agents": ["cue"],
                                "requester": "cue-expansion-batch4"})
            rec["plan"] = plan
            rec["planned_at_cst"] = now_cst()
            save()
            print(f"wave{wave_no} task{idx} {title} ticket={ticket} planned http={plan['http']}", flush=True)
            if plan["http"] in (401, 403, 429):
                return stop(f"task{idx} plan http {plan['http']}")
            if plan["http"] != 201 or plan["payload"].get("selected") != ["cue"] or plan["payload"].get("problems"):
                return stop(f"task{idx} plan abnormal {plan}")
            children = plan["payload"].get("children") or []
            if len(children) != 1:
                return stop(f"task{idx} children={children}")
            rec["parent"] = plan["payload"]["parent_task_id"]
            rec["child"] = children[0]
            save()
        wave["both_planned_at_cst"] = now_cst()
        save()
        # poll both interleaved until both terminal
        t0 = time.time()
        state = {r["index"]: {"unknown_since": None, "detail": None, "done": False} for r in recs}
        while not all(s["done"] for s in state.values()):
            statuses = {}
            for rec in recs:
                s = state[rec["index"]]
                if s["done"]:
                    statuses[rec["index"]] = "terminal"
                    continue
                detail = vps("task", {"parent": rec["parent"]})
                s["detail"] = detail
                ch = detail["children"][0] if detail["children"] else {}
                status, pstatus = ch.get("status"), detail["parent"].get("status")
                statuses[rec["index"]] = f"{status}/{pstatus}"
                elapsed = time.time() - t0
                if status in ("succeeded", "failed") and pstatus in ("succeeded", "failed"):
                    s["done"] = True
                    rec["detail_final"] = detail
                    rec["elapsed_s"] = round(elapsed, 1)
                    rec["provider_ref"] = ch.get("provider_ref_db")
                    save()
                    print(f"wave{wave_no} task{rec['index']} terminal {status}/{pstatus} elapsed={rec['elapsed_s']}s", flush=True)
                elif status in ("succeeded", "failed") and elapsed > 300:
                    rec["detail_at_parent_timeout"] = detail
                    save()
                    return stop(f"task{rec['index']} child terminal but parent not synthesized within 300s (parent={pstatus}); manual run forbidden")
                elif status == "unknown":
                    if s["unknown_since"] is None:
                        s["unknown_since"] = time.time()
                        rec["unknown_first_seen_cst"] = now_cst()
                        save()
                        print(f"wave{wave_no} task{rec['index']} unknown, observing auto-continuation", flush=True)
                    elif time.time() - s["unknown_since"] >= 240:
                        rec["detail_at_unknown_timeout"] = detail
                        save()
                        return stop(f"task{rec['index']} unknown persisted >=240s; manual run forbidden")
                if elapsed > 600 and not s["done"]:
                    rec["detail_at_timeout"] = detail
                    save()
                    return stop(f"task{rec['index']} not terminal within 10min (status={status})")
            wave["overlap_samples"].append({"at_cst": now_cst(), "statuses": statuses,
                                            "counts": (state[recs[-1]["index"]]["detail"] or {}).get("counts")})
            save()
            if not all(s["done"] for s in state.values()):
                time.sleep(10)
        # reconciliation: per-task DB + provider, wave global delta
        cr_after = credits()
        post = vps("baseline")
        wave["credits_after"] = cr_after
        wave["baseline_after"] = post
        cur = post["counts"]
        expect = {"tasks": 4, "dispatches": 2, "delivered": 2, "succeeded": 4, "unknown": 0, "in_flight": 0}
        delta = {k: cur[k] - prev_counts[k] for k in list(expect) + ["turns"]}
        wave["global_delta"] = delta
        wave_problems = []
        for k, v in expect.items():
            if delta[k] != v:
                wave_problems.append(f"wave global delta {k}={delta[k]} != {v}")
        if cur["alembic"] != prev_counts["alembic"]:
            wave_problems.append("alembic changed")
        err = check_baseline(post, ref_restarts)
        if err:
            wave_problems.append(err)
        if cr_after["total"] is None or cr_after["total"] < 1000:
            wave_problems.append(f"credits below 1000: {cr_after['total']}")
        elif prev_credits - cr_after["total"] > 200:
            wave_problems.append(f"credits drop >200/wave: {prev_credits} -> {cr_after['total']}")
        if ledger.get("credits_segment_start") is not None and ledger["credits_segment_start"] - cr_after["total"] > 600:
            wave_problems.append(f"credits cumulative drop >600: {ledger['credits_segment_start']} -> {cr_after['total']}")
        for rec in recs:
            detail, ch = rec["detail_final"], rec["detail_final"]["children"][0]
            scan = provider_scan(rec["provider_ref"], rec["ticket"]) if rec["provider_ref"] else None
            rec["provider_scan_final"] = scan
            problems = []
            if len(detail["children"]) != 1:
                problems.append("children != 1")
            if len(ch["dispatches"]) != 1 or not ch["dispatches"][0].endswith("|completed"):
                problems.append(f"dispatches {ch['dispatches']}")
            delivered_turns = [x for x in ch["turns"] if x.endswith("|delivered")]
            deferred_turns = [x for x in ch["turns"] if x.endswith("|deferred")]
            defer_events = [e for e in ch["events"] if e.startswith("dispatch_deferred_conversation_busy")]
            submitted_events = [e for e in ch["events"] if e.startswith("submitted|")]
            if len(delivered_turns) != 1:
                problems.append(f"delivered turns {ch['turns']}")
            if len(deferred_turns) != len(defer_events):
                problems.append(f"deferred turns {len(deferred_turns)} != defer events {len(defer_events)}")
            if len(submitted_events) != 1:
                problems.append(f"submitted events {len(submitted_events)}")
            dl_rids = [r.split("|")[-1] for r in ch.get("turn_request_ids", []) if r.startswith("delivered|")]
            sub_rids = [r.split("|")[0] for r in ch.get("submitted_request_ids", [])]
            sub_refs = [r.split("|")[-1] for r in ch.get("submitted_request_ids", [])]
            if len(dl_rids) != 1 or not dl_rids[0] or dl_rids != sub_rids:
                problems.append(f"request_id binding delivered={dl_rids} submitted={sub_rids}")
            elif ch.get("global_request_id_counts", {}).get(dl_rids[0]) != 1:
                problems.append(f"request_id global count {ch.get('global_request_id_counts')}")
            if sub_refs != [rec["provider_ref"]]:
                problems.append(f"submitted provider_ref {sub_refs} != {rec['provider_ref']}")
            if scan and scan.get("last_has_more"):
                problems.append("provider pagination incomplete")
            rec["deferred_turns"] = len(deferred_turns)
            refs = {rec["provider_ref"]}
            if ch["dispatches"]:
                refs.add(ch["dispatches"][0].split("|")[1])
            if ch["turns"]:
                refs.add(ch["turns"][0].split("|")[1])
            if len(refs) != 1 or not rec["provider_ref"]:
                problems.append(f"provider_ref mismatch {refs}")
            if ch["status"] != "succeeded" or detail["parent"].get("status") != "succeeded":
                problems.append(f"terminal not succeeded parent={detail['parent'].get('status')} child={ch['status']}")
            if rec["ticket"] not in (ch.get("result_text") or ""):
                problems.append("ticket not in result text")
            if not scan or scan["user_count"] != 1 or scan["assistant_count"] != 1:
                problems.append(f"provider marker counts user={scan and scan['user_count']} assistant={scan and scan['assistant_count']}")
            rec["reconciliation_problems"] = problems
            rec["reconciliation_pass"] = not problems
            save()
            print(f"wave{wave_no} task{rec['index']} reconciliation pass={rec['reconciliation_pass']} problems={problems}", flush=True)
        deferred_total = sum(r.get("deferred_turns", 0) for r in recs)
        if delta["turns"] != 2 + deferred_total:
            wave_problems.append(f"wave turns delta {delta['turns']} != delivered 2 + deferred {deferred_total}")
        wave["problems"] = wave_problems
        wave["wave_pass"] = not wave_problems and all(r["reconciliation_pass"] for r in recs)
        save()
        print(f"wave{wave_no} delta={delta} credits {prev_credits}->{cr_after['total']} wave_problems={wave_problems}", flush=True)
        if wave_problems or any(r["reconciliation_problems"] for r in recs):
            return stop(f"wave{wave_no} reconciliation/stop: wave={wave_problems} tasks={[r['reconciliation_problems'] for r in recs]}")
        prev_counts, prev_credits = cur, cr_after["total"]
    ledger["finished_cst"] = now_cst()
    ledger["final_counts"] = prev_counts
    save()
    print(f"BATCH COMPLETE {len(TASKS)}/{len(TASKS)}", flush=True)
    return True

if __name__ == "__main__":
    ok = main()
    sys.exit(0 if ok else 2)
