#!/usr/bin/env python3
"""Cue expansion batch2 orchestrator. Serial 4 tasks, stop conditions per plan S3,
three-way reconciliation per S4. Writes ledger.json + confirmations.md contemporaneously."""
import hashlib, json, re, secrets, subprocess, sys, time, urllib.request, urllib.error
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

BATCH_ID = "cue-expansion-batch4-20261212"
LEDGER_SCHEMA = "cue-batch4-remaining6/v4"

# Fresh ledger must carry the current schema from construction (Rev19,
# CUE-R18-1): the fresh path saves this dict as-is, and strict resume
# validation accepts only LEDGER_SCHEMA. Initializing with an older
# literal would make every fresh ledger unresumable after interruption.
ledger = {"batch": BATCH_ID, "ledger_schema": LEDGER_SCHEMA, "started_cst": now_cst(),
          "authorization": "user 2026-12-12 02:44 CST authorization relayed in review conversation (remaining 6, batch hard cap 8, PASS-then-dispatch)",
          "fix_status": "batch3 6/6 zero-manual PASS r1 (7071423); batch4 = 8 real tasks in 4 waves of concurrency 2 (both planned before either waited), zero-manual standard, manual coordinator/run FORBIDDEN, hard cap 8 no re-dispatch",
          "tasks": [], "waves": [], "stop": None}
WAVE_OF_INDEX = {3: 2, 4: 2, 5: 3, 6: 3, 7: 4, 8: 4}
COUNT_KEYS = ("tasks", "dispatches", "turns", "delivered", "succeeded", "unknown", "in_flight")

def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)

def _check_counts(c, where):
    if not isinstance(c, dict):
        raise ValueError(f"{where} counts missing/not an object")
    for k in COUNT_KEYS:
        if not isinstance(c.get(k), int) or isinstance(c.get(k), bool) or c[k] < 0:
            raise ValueError(f"{where} counts.{k} missing/not a non-negative int")
    if not isinstance(c.get("alembic"), str) or not c["alembic"]:
        raise ValueError(f"{where} counts.alembic missing")
    if c["unknown"] != 0 or c["in_flight"] != 0:
        raise ValueError(f"{where} counts unknown/in_flight nonzero")

DEFER_EVENT_TYPE = "dispatch_deferred_conversation_busy"
DEFER_EVENT_KEYS = {"event_id", "event_type", "task_index", "ticket", "child",
                    "provider_ref", "agent_id", "turn_id", "created_at"}
_EVENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{7,127}$")
_TURN_ID_RE = re.compile(r"^[0-9a-f]{32}$")  # adapter_turns.id PK (uuid4 hex, models.new_id)

def defer_event_problems(records, idx, ticket, child, provider_ref, seen_ids, seen_turns):
    """Structured defer-event evidence (Rev18, CUE-R17-1/R17-2).

    Each deferred adapter turn is identified by its database primary key
    (adapter_turns.id, exported by the helper) and bound item-by-item to
    one task_events row whose detail.turn_id carries that same key (the
    correlation field written at defer time; see plan Rev18 production
    pre-gate). No positional pairing, no agent|provider_ref|status tuple
    identity. seen_ids/seen_turns are ledger-global sets shared across
    every child/wave on BOTH fresh and resume paths, updated in place.
    """
    problems = []
    if not isinstance(records, list):
        return ["defer_events not a list"]
    for r in records:
        if not isinstance(r, dict) or set(r) != DEFER_EVENT_KEYS:
            problems.append(f"defer event record not structured/exact keys: {r!r:.120}")
            continue
        eid = r["event_id"]
        if not isinstance(eid, str) or not _EVENT_ID_RE.match(eid):
            problems.append(f"defer event_id invalid: {eid!r}")
        elif eid in seen_ids:
            problems.append(f"defer event_id duplicate: {eid}")
        else:
            seen_ids.add(eid)
        if r["event_type"] != DEFER_EVENT_TYPE:
            problems.append(f"defer event_type mismatch: {r['event_type']!r}")
        if r["task_index"] != idx or isinstance(r["task_index"], bool):
            problems.append(f"defer event task_index {r['task_index']!r} != {idx}")
        if r["ticket"] != ticket:
            problems.append("defer event ticket mismatch")
        if r["child"] != child:
            problems.append("defer event child mismatch")
        if r["provider_ref"] != provider_ref:
            problems.append("defer event provider_ref mismatch")
        if not isinstance(r["agent_id"], str) or not r["agent_id"]:
            problems.append(f"defer event agent_id invalid: {r['agent_id']!r}")
        tid = r["turn_id"]
        if not isinstance(tid, str) or not _TURN_ID_RE.match(tid):
            problems.append(f"defer turn_id not adapter_turns PK: {tid!r}")
        elif tid in seen_turns:
            problems.append(f"defer turn_id duplicate: {tid}")
        else:
            seen_turns.add(tid)
        ca = r["created_at"]
        try:
            datetime.fromisoformat(str(ca).replace("Z", "+00:00"))
        except (ValueError, TypeError):
            problems.append(f"defer event created_at invalid: {ca!r}")
    return problems

def build_defer_event_records(ch, idx, ticket, child, provider_ref, seen_ids, seen_turns):
    """Fresh path: bind deferred adapter turns to defer events by turn_id.

    Helper exports turns as id|agent_id|provider_ref|delivery_status
    (id = adapter_turns primary key) and defer_event_rows as
    id|event_type|created_at|detail_turn_id|detail_agent_id from the
    same task's task_events. Binding is by detail.turn_id == turn PK
    lookup only; row order is irrelevant. A defer event without
    detail.turn_id (legacy rows written before the Rev18 correlation
    field) fails closed. seen_ids/seen_turns are the caller-owned
    ledger-global sets, so duplicates across children/waves fail the
    fresh batch before later waves run.
    """
    deferred = {}  # turn_id -> agent_id
    problems, records = [], []
    for row in ch.get("turns", []):
        parts = row.split("|") if isinstance(row, str) else []
        if len(parts) != 4:
            problems.append(f"turn row malformed (want id|agent|provider_ref|status): {row!r}")
            continue
        tid, agent, pref, status = parts
        if status != "deferred":
            continue
        if not _TURN_ID_RE.match(tid):
            problems.append(f"deferred turn id not adapter_turns PK: {tid!r}")
            continue
        if tid in deferred:
            problems.append(f"deferred turn id repeated in helper rows: {tid}")
            continue
        if pref != provider_ref:
            problems.append(f"deferred turn {tid} provider_ref {pref!r} != {provider_ref!r}")
        deferred[tid] = agent
    rows = ch.get("defer_event_rows")
    if not isinstance(rows, list):
        return [], problems + ["defer_event_rows missing/not a list"], sorted(deferred)
    if len(deferred) != len(rows):
        problems.append(f"deferred turns {len(deferred)} != defer events {len(rows)}")
    bound = set()
    for row in rows:
        parts = row.split("|") if isinstance(row, str) else []
        if len(parts) != 5:
            problems.append(f"defer event row malformed: {row!r}")
            continue
        eid, etype, created, tid, agent = parts
        if not tid:
            problems.append(f"defer event {eid} missing detail.turn_id correlation (legacy row, fail closed)")
            continue
        if tid not in deferred:
            problems.append(f"defer event {eid} detail.turn_id {tid} not a deferred turn of this task")
            continue
        if tid in bound:
            problems.append(f"deferred turn {tid} bound by more than one defer event")
            continue
        if agent != deferred[tid]:
            problems.append(f"defer event {eid} detail.agent_id {agent!r} != turn agent {deferred[tid]!r}")
            continue
        bound.add(tid)
        records.append({"event_id": eid, "event_type": etype, "task_index": idx,
                        "ticket": ticket, "child": child, "provider_ref": provider_ref,
                        "agent_id": agent, "turn_id": tid, "created_at": created})
    for tid in sorted(set(deferred) - bound):
        problems.append(f"deferred turn {tid} has no bound defer event")
    problems += defer_event_problems(records, idx, ticket, child, provider_ref,
                                     seen_ids, seen_turns)
    return records, problems, sorted(deferred)


def validate_resume_ledger(prior):
    """Strict identity/continuity validation of a prior remaining-6 ledger.

    Returns (done_count, prev_counts, prev_credits, ref_restarts) only for an
    exact reconciled prefix [3,4] or [3,4,5,6] with matching fixed tickets,
    wave records and anchors. Any missing/contradictory/unknown field raises
    ValueError; callers must fail closed and never fall back to fresh paths.
    """
    if not isinstance(prior, dict):
        raise ValueError("prior ledger is not an object")
    if prior.get("ledger_schema") != LEDGER_SCHEMA:
        raise ValueError(f"unknown ledger_schema {prior.get('ledger_schema')!r}")
    if prior.get("batch") != BATCH_ID:
        raise ValueError(f"batch mismatch {prior.get('batch')!r}")
    if prior.get("stop") is not None:
        raise ValueError("prior ledger has stop")
    if "02:44" not in str(prior.get("authorization", "")):
        raise ValueError("authorization marker mismatch")
    tasks, waves = prior.get("tasks"), prior.get("waves")
    if not isinstance(tasks, list) or not isinstance(waves, list):
        raise ValueError("tasks/waves missing or not lists")
    if len(tasks) not in (2, 4):
        raise ValueError(f"done count {len(tasks)} is not a resumable prefix (2 or 4)")
    expect_idx = list(range(3, 3 + len(tasks)))
    if [t.get("index") if isinstance(t, dict) else None for t in tasks] != expect_idx:
        raise ValueError(f"task index sequence != continuous prefix {expect_idx}")
    parents, children, refs = set(), set(), set()
    seen_event_ids, seen_turn_ids = set(), set()
    for t in tasks:
        idx = t["index"]
        if t.get("wave") != WAVE_OF_INDEX[idx]:
            raise ValueError(f"task{idx} wave {t.get('wave')!r} != {WAVE_OF_INDEX[idx]}")
        if t.get("ticket") != FIXED_TICKETS[idx]:
            raise ValueError(f"task{idx} ticket mismatch")
        if t.get("title") != TASKS[idx - 1][0]:
            raise ValueError(f"task{idx} title mismatch")
        if t.get("reconciliation_pass") is not True or t.get("reconciliation_problems") != []:
            raise ValueError(f"task{idx} not cleanly reconciled")
        conf = t.get("confirmation")
        if not isinstance(conf, dict) or conf.get("task_index") != idx or conf.get("wave") != WAVE_OF_INDEX[idx] or conf.get("ticket") != FIXED_TICKETS[idx]:
            raise ValueError(f"task{idx} confirmation identity mismatch")
        for key, seen in (("parent", parents), ("child", children), ("provider_ref", refs)):
            v = t.get(key)
            if not isinstance(v, str) or not v or v in seen:
                raise ValueError(f"task{idx} {key} missing/empty/duplicate")
            seen.add(v)
        dt, de, dl = t.get("deferred_turns"), t.get("defer_events"), t.get("delivered_turns")
        if not isinstance(dt, int) or isinstance(dt, bool) or dt < 0:
            raise ValueError(f"task{idx} deferred_turns missing/invalid")
        if not isinstance(de, list) or len(de) != dt:
            raise ValueError(f"task{idx} defer_events do not bind deferred_turns={dt}")
        de_probs = defer_event_problems(de, idx, FIXED_TICKETS[idx], t.get("child"),
                                        t.get("provider_ref"), seen_event_ids, seen_turn_ids)
        if de_probs:
            raise ValueError(f"task{idx} defer event evidence invalid: {de_probs}")
        if not isinstance(dl, int) or isinstance(dl, bool) or dl != 1:
            raise ValueError(f"task{idx} delivered_turns {dl!r} != 1")
        scan_probs = provider_scan_problems(t.get("provider_scan_final"),
                                             t.get("provider_ref"), FIXED_TICKETS[idx])
        if scan_probs:
            raise ValueError(f"task{idx} provider_scan_final not bound: {scan_probs}")
    expect_waves = [2] if len(tasks) == 2 else [2, 3]
    if [w.get("wave") if isinstance(w, dict) else None for w in waves] != expect_waves:
        raise ValueError(f"wave sequence != {expect_waves}")
    base = prior.get("baseline")
    if not isinstance(base, dict) or not isinstance(base.get("containers"), dict) or len(base["containers"]) != 6:
        raise ValueError("baseline/containers anchor missing")
    _check_counts(base.get("counts"), "baseline")
    if base.get("health") != [200, "ok"] or base.get("ready") != [200, "ready"]:
        raise ValueError("baseline health/ready anchor abnormal")
    bcue = base.get("cue")
    if not isinstance(bcue, dict) or bcue.get("status") != "healthy" or bcue.get("revision") != 6:
        raise ValueError("baseline cue registry anchor abnormal")
    ref_restarts = {}
    for name, c in base["containers"].items():
        if not isinstance(c, dict) or not isinstance(c.get("restart_count"), int) or isinstance(c.get("restart_count"), bool) or c["restart_count"] < 0:
            raise ValueError(f"baseline container {name} restart_count missing")
        ref_restarts[name] = c["restart_count"]
    seg = prior.get("credits_segment_start")
    if not _is_num(seg):
        raise ValueError("credits_segment_start anchor missing")
    # Semantic anchor continuity (Rev15, CUE-R14-2): shape alone never passes.
    expect_delta = {"tasks": 4, "dispatches": 2, "delivered": 2,
                    "succeeded": 4, "unknown": 0, "in_flight": 0}
    prev_counts, prev_credits = base["counts"], seg
    for w in waves:
        wn = w["wave"]
        if w.get("wave_pass") is not True or w.get("problems") != []:
            raise ValueError(f"wave{wn} not cleanly passed")
        _check_counts(w.get("counts_before"), f"wave{wn}.counts_before")
        ba = w.get("baseline_after")
        if not isinstance(ba, dict):
            raise ValueError(f"wave{wn} baseline_after missing")
        _check_counts(ba.get("counts"), f"wave{wn}.baseline_after")
        if w["counts_before"] != prev_counts:
            raise ValueError(f"wave{wn} counts_before breaks continuity with prior anchor")
        if ba["counts"]["alembic"] != base["counts"]["alembic"]:
            raise ValueError(f"wave{wn} alembic anchor changed")
        if ba.get("health") != [200, "ok"] or ba.get("ready") != [200, "ready"]:
            raise ValueError(f"wave{wn} baseline_after health/ready abnormal")
        acue = ba.get("cue")
        if not isinstance(acue, dict) or acue.get("status") != "healthy" or acue.get("revision") != 6:
            raise ValueError(f"wave{wn} baseline_after cue registry abnormal")
        acont = ba.get("containers")
        if not isinstance(acont, dict) or set(acont) != set(ref_restarts) or any(
                not isinstance(acont[n], dict) or acont[n].get("restart_count") != ref_restarts[n]
                for n in ref_restarts):
            raise ValueError(f"wave{wn} baseline_after container restarts break continuity")
        delta = w.get("global_delta")
        if not isinstance(delta, dict) or set(delta) != set(expect_delta) | {"turns"}:
            raise ValueError(f"wave{wn} global_delta keys invalid")
        for k, v in expect_delta.items():
            if delta[k] != v or delta[k] != ba["counts"][k] - w["counts_before"][k]:
                raise ValueError(f"wave{wn} global_delta.{k}={delta[k]!r} contradicts counts anchors")
        deferred_sum = sum(t["deferred_turns"] for t in tasks if t["wave"] == wn)
        if not isinstance(delta["turns"], int) or isinstance(delta["turns"], bool) or delta["turns"] != 2 + deferred_sum or delta["turns"] != ba["counts"]["turns"] - w["counts_before"]["turns"]:
            raise ValueError(f"wave{wn} global_delta.turns={delta['turns']!r} != delivered 2 + deferred {deferred_sum} or contradicts counts anchors")
        if not _is_num(w.get("credits_before")) or w["credits_before"] != prev_credits:
            raise ValueError(f"wave{wn} credits_before breaks continuity with prior anchor")
        ca = w.get("credits_after")
        if not isinstance(ca, dict) or ca.get("http") != 200 or not _is_num(ca.get("total")):
            raise ValueError(f"wave{wn} credits_after anchor missing/invalid")
        drop = w["credits_before"] - ca["total"]
        if drop < 0 or drop > 200 or ca["total"] < 1000:
            raise ValueError(f"wave{wn} credits drop {drop} impossible/out of bounds")
        prev_counts, prev_credits = ba["counts"], ca["total"]
    if prev_credits < 1000 or not (0 <= seg - prev_credits <= 600):
        raise ValueError("credits anchors out of bounds")
    bk = prior.get("backup")
    if not isinstance(bk, dict) or bk.get("pg_restore_list_exit") != 0 or not _is_num(bk.get("bytes")) or bk["bytes"] <= 0:
        raise ValueError("backup anchor missing/invalid")
    sha = bk.get("sha256")
    if not isinstance(sha, str) or len(sha) != 64 or any(ch not in "0123456789abcdef" for ch in sha):
        raise ValueError("backup sha256 anchor invalid")
    import re as _re
    if not isinstance(bk.get("path"), str) or not _re.match(
            r"^/root/amos-backups/amos-db-cue-batch4-\d{8}T\d{6}Z\.dump$", bk["path"]):
        raise ValueError("backup path anchor invalid")
    if bk.get("mode") != "0o600":
        raise ValueError("backup mode anchor invalid")
    toc = bk.get("toc_entries_line")
    m = _re.search(r"TOC Entries:\s*(\d+)", toc) if isinstance(toc, str) else None
    if not m or int(m.group(1)) <= 0:
        raise ValueError("backup toc_entries anchor invalid")
    if not isinstance(bk.get("table_data_entries"), int) or bk["table_data_entries"] <= 0:
        raise ValueError("backup table_data_entries anchor invalid")
    if not isinstance(bk.get("at_utc"), str) or not bk["at_utc"]:
        raise ValueError("backup at_utc anchor missing")
    return len(tasks), waves[-1]["baseline_after"]["counts"], prev_credits, ref_restarts

PROVIDER_TERMINAL_STATUSES = {"stopped"}
# Evidence basis: every accepted provider task in batch3/batch4 wave1 scans
# reported task_status "stopped". Any other status (including unverified
# terminal-looking strings) fails closed until evidenced and reviewed.

def provider_scan_problems(scan, provider_ref, ticket):
    """Bind a provider scan to the exact task/ticket/marker conversation.

    Pagination/event-ID uniqueness alone is not acceptance: the scan must
    prove it belongs to provider_ref, carries this ticket, task.detail
    succeeded with an accepted terminal status, and contains exactly one
    user and one assistant marker event for the ticket.
    """
    problems = []
    if not isinstance(scan, dict) or not scan:
        return ["provider scan missing"]
    if not provider_ref or scan.get("provider_ref") != provider_ref:
        problems.append(f"provider scan provider_ref {scan.get('provider_ref')!r} != {provider_ref!r}")
    if not ticket or scan.get("ticket") != ticket:
        problems.append(f"provider scan ticket {scan.get('ticket')!r} != {ticket!r}")
    if scan.get("task_detail_http") != 200:
        problems.append(f"provider task.detail http {scan.get('task_detail_http')!r} != 200")
    if scan.get("task_status") not in PROVIDER_TERMINAL_STATUSES:
        problems.append(f"provider task_status {scan.get('task_status')!r} not accepted terminal {sorted(PROVIDER_TERMINAL_STATUSES)}")
    if scan.get("last_has_more") is not False:
        problems.append("provider pagination incomplete")
    total, unique = scan.get("total_events"), scan.get("unique_event_ids")
    if not isinstance(total, int) or isinstance(total, bool) or total < 2 or unique != total:
        problems.append(f"provider event id duplication/total {unique!r}/{total!r}")
    markers = scan.get("marker_events")
    if not isinstance(markers, list) or not markers:
        problems.append("provider marker_events empty/missing")
        markers = []
    types = [e.get("type") if isinstance(e, dict) else None for e in markers]
    ids = [e.get("id") if isinstance(e, dict) else None for e in markers]
    if sorted(types) != ["assistant_message", "user_message"]:
        problems.append(f"provider marker event types {types} != one user + one assistant")
    if any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids):
        problems.append(f"provider marker event ids invalid/duplicate {ids}")
    for e in markers:
        sha = e.get("sha256") if isinstance(e, dict) else None
        if not isinstance(sha, str) or len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
            problems.append("provider marker event sha256 invalid")
            break
    if scan.get("user_count") != types.count("user_message") or scan.get("user_count") != 1:
        problems.append(f"provider user_count {scan.get('user_count')!r} != 1")
    if scan.get("assistant_count") != types.count("assistant_message") or scan.get("assistant_count") != 1:
        problems.append(f"provider assistant_count {scan.get('assistant_count')!r} != 1")
    return problems

def request_id_problems(ch, provider_ref, scan, ticket):
    """R7 v5 request_id binding checks; returns problem strings (empty = pass).

    Field paths (production schema): delivered turn detail->>'request_id'
    (manus_cue mark delivered detail={"request_id": ...}); submitted event
    detail->'detail'->>'request_id' and detail->>'provider_ref' (tasks.py
    _event submitted detail={"provider_ref":..., "detail": result.detail},
    result.detail carries request_id).
    """
    problems = []
    dl_rids = [r.split("|")[-1] for r in ch.get("turn_request_ids", []) if r.startswith("delivered|")]
    sub = ch.get("submitted_request_ids", [])
    sub_rids = [r.split("|")[0] for r in sub]
    sub_refs = [r.split("|")[-1] if "|" in r else "" for r in sub]
    if len(dl_rids) != 1 or not dl_rids[0]:
        problems.append(f"delivered request_id missing/empty/multiple {dl_rids}")
    if len(sub_rids) != 1 or not sub_rids[0]:
        problems.append(f"submitted request_id missing/empty/multiple {sub_rids}")
    if len(dl_rids) == 1 and dl_rids[0] and len(sub_rids) == 1 and sub_rids[0] and dl_rids != sub_rids:
        problems.append(f"request_id binding delivered={dl_rids} submitted={sub_rids}")
    if len(dl_rids) == 1 and dl_rids[0]:
        cnt = ch.get("global_request_id_counts", {}).get(dl_rids[0])
        if cnt != 1:
            problems.append(f"request_id global count {cnt!r} != 1")
    if sub_refs != [provider_ref] or not provider_ref:
        problems.append(f"submitted provider_ref {sub_refs} != {provider_ref}")
    problems += provider_scan_problems(scan, provider_ref, ticket)
    return problems

def main():
    existing = HERE / "ledger.json"
    if existing.exists():
        try:
            prior = json.loads(existing.read_text())
            done_n, prev_counts, prev_credits, ref_restarts = validate_resume_ledger(prior)
        except Exception as e:
            print(f"REFUSE: prior ledger failed strict resume validation ({e}); no redispatch, no fresh fallback")
            return False
        ledger.update(prior)
        print(f"resume: {done_n} task(s) strictly validated, continuing at task{done_n + 3}")
        return run_waves(done_n + 2, prev_counts, prev_credits, ref_restarts)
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
    # Ledger-global defer uniqueness (CUE-R17-2): one shared pair of sets
    # for the whole fresh batch, seeded from any strictly validated
    # resumed prefix so cross-boundary duplicates also fail closed.
    seen_event_ids, seen_turn_ids = set(), set()
    for t in ledger.get("tasks", []):
        for e in t.get("defer_events") or []:
            if isinstance(e, dict):
                seen_event_ids.add(e.get("event_id"))
                seen_turn_ids.add(e.get("turn_id"))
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
            defer_events, defer_probs, deferred_turns = build_defer_event_records(
                ch, rec["index"], rec["ticket"], ch.get("child"), rec["provider_ref"],
                seen_event_ids, seen_turn_ids)
            submitted_events = [e for e in ch["events"] if e.startswith("submitted|")]
            if len(delivered_turns) != 1:
                problems.append(f"delivered turns {ch['turns']}")
            problems += defer_probs
            if len(submitted_events) != 1:
                problems.append(f"submitted events {len(submitted_events)}")
            rec["delivered_turns"] = len(delivered_turns)
            rec["deferred_turns"] = len(deferred_turns)
            rec["defer_events"] = defer_events
            problems += request_id_problems(ch, rec["provider_ref"], scan, rec["ticket"])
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
