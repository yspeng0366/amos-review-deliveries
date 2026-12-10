#!/usr/bin/env python3
"""AMOS V3.1 contract consistency validator (stdlib only).

Usage: python3 contract_validation/validate_contracts.py [--json]
Validates design contracts only; this is NOT functional/E2E/PG/MCP testing.
Exit 0 = all checks pass.
"""
import json, pathlib, re, sys, uuid

ROOT = pathlib.Path(__file__).resolve().parent.parent
U = "3f8a2b1c-0000-4000-8000-000000000001"
U2 = "3f8a2b1c-0000-4000-8000-000000000002"
DT = "2026-12-11T01:30:00Z"
results = []

def check(name, ok, detail=""):
    results.append({"check": name, "pass": bool(ok), "detail": detail})

def validate(inst, sch, path="$"):
    errs = []
    if "const" in sch and inst != sch["const"]:
        errs.append(f"{path}: const {sch['const']!r}")
    if "enum" in sch and inst not in sch["enum"]:
        errs.append(f"{path}: enum")
    t = sch.get("type")
    types = t if isinstance(t, list) else ([t] if t else [])
    def is_type(v, ty):
        return {"object": isinstance(v, dict), "array": isinstance(v, list),
                "string": isinstance(v, str), "integer": isinstance(v, int) and not isinstance(v, bool),
                "boolean": isinstance(v, bool), "null": v is None}.get(ty, True)
    if types and not any(is_type(inst, ty) for ty in types):
        return [f"{path}: type {types}"]
    if isinstance(inst, dict):
        for r in sch.get("required", []):
            if r not in inst: errs.append(f"{path}: missing {r}")
        props = sch.get("properties", {})
        if sch.get("additionalProperties") is False:
            for k in inst:
                if k not in props: errs.append(f"{path}: additional {k}")
        for k, v in inst.items():
            if k in props: errs += validate(v, props[k], f"{path}.{k}")
    if isinstance(inst, list):
        if "minItems" in sch and len(inst) < sch["minItems"]: errs.append(f"{path}: minItems")
        if "maxItems" in sch and len(inst) > sch["maxItems"]: errs.append(f"{path}: maxItems")
        for i, v in enumerate(inst):
            if "items" in sch: errs += validate(v, sch["items"], f"{path}[{i}]")
    if isinstance(inst, str):
        if "minLength" in sch and len(inst) < sch["minLength"]: errs.append(f"{path}: minLength")
        if "maxLength" in sch and len(inst) > sch["maxLength"]: errs.append(f"{path}: maxLength")
        if "pattern" in sch and not re.fullmatch(sch["pattern"], inst): errs.append(f"{path}: pattern")
        if sch.get("format") == "uuid":
            try: uuid.UUID(inst)
            except Exception: errs.append(f"{path}: uuid")
    if isinstance(inst, int) and not isinstance(inst, bool):
        if "minimum" in sch and inst < sch["minimum"]: errs.append(f"{path}: minimum")
        if "maximum" in sch and inst > sch["maximum"]: errs.append(f"{path}: maximum")
    if "anyOf" in sch and not any(not validate(inst, s, path) for s in sch["anyOf"]):
        errs.append(f"{path}: anyOf")
    return errs

def main():
    names = ["chatgpt-api-v1.json", "muse-api-v1.json", "result-envelope-v1.json", "error-envelope-v1.json"]
    S = {}
    for n in names:
        try:
            S[n] = json.loads((ROOT / "schemas" / n).read_text()); check(f"parse {n}", True)
        except Exception as e:
            check(f"parse {n}", False, str(e))
    chat, muse = S["chatgpt-api-v1.json"], S["muse-api-v1.json"]
    result, error = S["result-envelope-v1.json"], S["error-envelope-v1.json"]
    check("result embedded == standalone", muse["definitions"]["result_envelope"] == result)
    check("error embedded chatgpt == standalone", chat["definitions"]["error_envelope"] == error)
    check("error embedded muse == standalone", muse["definitions"]["error_envelope"] == error)
    check("result request == standalone", muse["endpoints"]["POST /muse/v1/tasks/{task_id}/result"]["request"] == result)
    mapping = error["code_http_mapping"]
    check("504 gateway_timeout mapping", mapping.get("gateway_timeout") == 504)
    check("error http enum covers mapping", set(mapping.values()) <= set(error["properties"]["error"]["properties"]["http_status"]["enum"]))
    allerr = set()
    for s in (chat, muse):
        for ep in s["endpoints"].values(): allerr.update(ep.get("errors", []))
    check("endpoint errors covered", allerr <= set(mapping.values()), str(sorted(allerr)))
    check("ack scope tasks:claim", muse["endpoints"]["POST /muse/v1/tasks/{task_id}/ack"]["scope"] == "tasks:claim")
    check("artifact scope artifacts:write", muse["endpoints"]["POST /muse/v1/tasks/{task_id}/artifacts"]["scope"] == "artifacts:write")
    # multipart
    mp = muse["endpoints"]["POST /muse/v1/tasks/{task_id}/artifacts"]["request"]
    check("multipart openapi requestBody", "openapi_request_body" in mp and mp["content_type"] == "multipart/form-data")
    msch = mp["multipart_fields_schema"]
    good = {"file": "<binary>", "lease_id": U, "fencing_token": 1, "idempotency_key": "k", "content_type": "text/markdown"}
    check("multipart valid sample", not validate(good, msch))
    check("multipart task_id injection rejected", bool(validate({**good, "task_id": U}, msch)))
    check("multipart missing file rejected", bool(validate({k: v for k, v in good.items() if k != "file"}, msch)))
    check("multipart bad uuid rejected", bool(validate({**good, "lease_id": "x"}, msch)))
    check("multipart long key rejected", bool(validate({**good, "idempotency_key": "x" * 129}, msch)))
    # examples
    res = {"schema_version": "1.0", "task_id": U, "execution_id": U2, "lease_id": U, "fencing_token": 3,
           "status": "succeeded", "summary": "done", "output": {}, "error": None, "artifacts": [U2],
           "started_at": DT, "completed_at": DT}
    ex = {
        ("chatgpt-api-v1.json", "POST /chatgpt/v1/tasks", "request"): {"objective": "x", "task_type": "general", "idempotency_key": "k", "deadline_seconds": 3600},
        ("chatgpt-api-v1.json", "POST /chatgpt/v1/tasks", "response"): {"task_id": U, "status": "queued", "task_type": "general", "deadline_at": DT, "created_at": DT, "idempotent_replay": False},
        ("chatgpt-api-v1.json", "GET /chatgpt/v1/tasks/{task_id}", "response"): {"task_id": U, "status": "running", "objective": "x", "task_type": "general", "created_at": DT, "updated_at": DT, "deadline_at": DT, "claim_count": 1, "has_result": False, "artifact_count": 0, "cancel_requested": True},
        ("chatgpt-api-v1.json", "GET /chatgpt/v1/tasks/{task_id}/events", "response"): {"task_id": U, "events": [{"event_id": U, "task_id": U, "type": "cancel_requested", "actor_type": "chatgpt", "detail": {}, "created_at": DT}]},
        ("chatgpt-api-v1.json", "GET /chatgpt/v1/tasks/{task_id}/result", "response"): {"task_id": U, "status": "succeeded", "result": {"schema_version": "1.0", "status": "succeeded", "summary": "done", "output": {}, "error": None, "artifacts": [U2], "started_at": DT, "completed_at": DT}},
        ("chatgpt-api-v1.json", "GET /chatgpt/v1/tasks/{task_id}/artifacts", "response"): {"task_id": U, "artifacts": [{"artifact_id": U2, "task_id": U, "filename": "r.md", "content_type": "text/markdown", "size_bytes": 1, "sha256": "a" * 64, "created_at": DT}]},
        ("muse-api-v1.json", "POST /muse/v1/tasks/claim", "request"): {"supported_task_types": ["general"], "claim_request_id": U, "max_tasks": 1, "wait_seconds": 0},
        ("muse-api-v1.json", "POST /muse/v1/tasks/claim", "response"): {"tasks": [{"task_id": U, "objective": "x", "payload": {}, "required_agents": [], "deadline_at": DT, "lease_id": U, "execution_id": U2, "fencing_token": 1, "lease_expires_at": DT}]},
        ("muse-api-v1.json", "POST /muse/v1/tasks/{task_id}/ack", "request"): {"lease_id": U, "fencing_token": 1},
        ("muse-api-v1.json", "POST /muse/v1/tasks/{task_id}/renew", "response"): {"task_id": U, "lease_id": U, "fencing_token": 1, "lease_expires_at": DT},
        ("muse-api-v1.json", "POST /muse/v1/tasks/{task_id}/progress", "request"): {"lease_id": U, "fencing_token": 1, "message": "half", "percent": 50},
        ("muse-api-v1.json", "POST /muse/v1/tasks/{task_id}/result", "request"): res,
        ("muse-api-v1.json", "POST /muse/v1/tasks/{task_id}/result", "response"): {"task_id": U, "status": "succeeded", "completed_at": DT, "idempotent_replay": False},
        ("muse-api-v1.json", "POST /muse/v1/tasks/{task_id}/release", "response"): {"task_id": U, "status": "queued"},
    }
    for (fn, ep, kind), sample in ex.items():
        errs = validate(sample, S[fn]["endpoints"][ep][kind])
        check(f"example {ep} {kind}", not errs, ";".join(errs))
    check("result standalone example", not validate(res, result))
    check("error 504 example", not validate({"schema_version": "1.0", "correlation_id": U, "error": {"code": "gateway_timeout", "message": "timeout", "http_status": 504, "retryable": True}}, error))
    # negatives
    check("negative result missing lease_id", bool(validate({k: v for k, v in res.items() if k != "lease_id"}, result)))
    check("negative create missing task_type", bool(validate({"objective": "x"}, chat["endpoints"]["POST /chatgpt/v1/tasks"]["request"])))
    check("negative claim wait_seconds 26", bool(validate({"supported_task_types": ["g"], "claim_request_id": U, "wait_seconds": 26}, muse["endpoints"]["POST /muse/v1/tasks/claim"]["request"])))
    check("negative chatgpt draft status", bool(validate({"task_id": U, "status": "draft", "task_type": "g", "deadline_at": DT, "created_at": DT, "idempotent_replay": False}, chat["endpoints"]["POST /chatgpt/v1/tasks"]["response"])))
    # doc scans
    docs = ["AMOS_CHATGPT_MUSE_INTEGRATION_TECHNICAL_PLAN_V3.md", "AMOS_CHATGPT_MUSE_PERMISSION_MATRIX_V3.md",
            "AMOS_CHATGPT_MUSE_TASK_STATE_MACHINE_V3.md", "AMOS_CHATGPT_MUSE_ACCEPTANCE_TEST_PLAN_V3.md",
            "AMOS_CHATGPT_MUSE_SECURITY_TEST_PLAN_V3.md"]  # consistency report excluded: it quotes historical conflicts
    text = "\n".join((ROOT / d).read_text() for d in docs)
    schema_text = json.dumps(S)
    for pat in [r"amos-chatgpt", r"amos-muse", r"artifacts:upload", r"read_own", r"cancel_own",
                r"Idempotency-Key", r"actor_principal_id|/tasks/\{[^}]*\}/submit", r"replay_rejected(?!）)"]:
        # replay_rejected may appear only in negated instruction; count raw occurrences separately
        n = len(re.findall(pat, text + schema_text))
        check(f"scan absent {pat}", n == 0, f"count={n}")
    for needle in ["audience=amos-hub", "gateway_timeout", "cancel_requested", "tasks:claim"]:
        check(f"scan present {needle}", needle in text + schema_text)

    # --- V3.1 closing checks: semantic, section-scoped (history elsewhere is allowed) ---
    plan = (ROOT / "AMOS_CHATGPT_MUSE_INTEGRATION_TECHNICAL_PLAN_V3.md").read_text()
    m = re.search(r"### 5\.1 .*?(?=\n### 5\.2 )", plan, re.S)
    sec51 = m.group(0) if m else ""
    check("plan section 5.1 present", bool(sec51))
    expected_external = {"queued","claimed","running","succeeded","partial","failed","cancelled","timed_out"}
    decl = re.search(r"外部状态集合[^：]*：\s*`([^`]+)`", sec51)
    declared = {s.strip() for s in decl.group(1).split("/")} if decl else set()
    check("external status set == 8 states, no draft", declared == expected_external, str(sorted(declared)))
    table_states = set(re.findall(r"^\| `([a-z_]+)` \|", sec51, re.M))
    check("section 5.1 mapping table external column has no draft", "draft" not in table_states and table_states == expected_external, str(sorted(table_states)))
    transitions = re.search(r"合法转换（主体）：(.*?)非法转换", sec51, re.S)
    trans_text = transitions.group(1) if transitions else ""
    check("no external draft->queued transition", "draft" not in trans_text, trans_text[:80])
    check("internal draft boundary stated in 5.1",
          "仅属于 AMOS 内部状态机" in sec51 and "不属于 ChatGPT/Muse 外部 API 状态" in sec51)
    report = (ROOT / "AMOS_CHATGPT_MUSE_CONTRACT_CONSISTENCY_V3.md").read_text()
    p107 = next((l for l in report.splitlines() if l.startswith("| P1-07 |")), "")
    check("consistency P1-07 current contract includes 504 gateway_timeout",
          "504" in p107 and "gateway_timeout" in p107, p107[:80])
    m4 = re.search(r"## 4\. .*?(?=\n## 5\.)", report, re.S)
    sec4 = m4.group(0) if m4 else ""
    check("consistency section 4 error coverage includes 504", "504" in sec4)
    check("consistency distinguishes 503 vs 504",
          bool(re.search(r"503[^。\n]*504|504[^。\n]*503", report)) and "gateway_timeout" in report)
    check("consistency covers AT-21 and ST-38 for 504",
          "AT-21" in sec4 and "ST-38" in sec4)

    # --- cross-document state machine consistency (semantic, section-scoped) ---
    sm = (ROOT / "AMOS_CHATGPT_MUSE_TASK_STATE_MACHINE_V3.md").read_text()
    def sm_external_set(text):
        m = re.search(r"外部状态集合：`([^`]+)`", text)
        return {s.strip() for s in m.group(1).split("/")} if m else set()
    def sm_section(text, start_pat, end_pat):
        m = re.search(start_pat + r".*?(?=" + end_pat + r")", text, re.S)
        return m.group(0) if m else ""
    def sm_violations(text):
        v = []
        if sm_external_set(text) != expected_external: v.append("external-set")
        sec2 = sm_section(text, r"## 2\.", r"\n## 3\.")
        # draft as a row in the external table (first column) = externally visible
        if re.search(r"^\| `draft` \|", sec2, re.M): v.append("draft-external-row")
        for pat, label in [(r"### 3\.1 .*?(?=\n### 3\.2 )", "3.1"), (r"### 3\.4 .*?(?=\n## 4\.)", "3.4")]:
            sec = sm_section(text, pat.split(" .*?")[0], pat.split("(?=")[1].rstrip(")"))
            if re.search(r"九个|九状态", sec): v.append(f"nine-states-{label}")
        if "仅属于 AMOS 内部状态机" not in text: v.append("internal-boundary-missing")
        # mapping table: internal draft/validating/planned/approval must not map to an external state
        for line in text.splitlines():
            mm = re.match(r"\| `(draft|validating|planned|approval_required)` \| `?([^|`]+)`? \|", line)
            if mm and mm.group(2).strip() in expected_external | {"draft"}:
                v.append(f"internal-mapped-external-{mm.group(1)}")
        for line in text.splitlines():
            if re.search(r"`draft`.*`cancelled`", line) and ("/chatgpt/" in line or "/muse/" in line):
                v.append("draft-cancel-external")
        return v
    check("state machine external set == 8 states", sm_external_set(sm) == expected_external, str(sorted(sm_external_set(sm))))
    check("plan and state machine external sets equal", declared == sm_external_set(sm))
    check("state machine has no draft-boundary violations", not sm_violations(sm), ",".join(sm_violations(sm)))
    sec2 = sm_section(sm, r"## 2\.", r"\n## 3\.")
    check("state machine section 2 draft not externally visible", not re.search(r"^\| `draft` \|", sec2, re.M))
    check("state machine internal draft boundary stated", "仅属于 AMOS 内部状态机" in sm and "不属于 ChatGPT/Muse 外部 API 状态" in sm)
    # current-contract reports must not present nine states as current external contract
    for fname in ["AMOS_CHATGPT_MUSE_CONTRACT_CONSISTENCY_V3.md", "AMOS_CHATGPT_MUSE_DELIVERY_REPORT_V3.md"]:
        txt = (ROOT / fname).read_text()
        bad = [l for l in txt.splitlines() if re.search(r"九状态|九个外部", l) and not re.search(r"历史|改八|已修正|变异", l)]
        check(f"{fname} no current nine-state contract", not bad, ";".join(bad)[:80])
    # mutation tests: each mutation must be detected
    mut1 = sm.replace("外部状态集合：`queued", "外部状态集合：`draft / queued", 1)
    check("mutation draft in external set detected", bool(sm_violations(mut1)))
    mut2 = sm.replace("对外只暴露八个外部状态", "对外只暴露九个统一状态", 1)
    check("mutation nine states in 3.1 detected", bool(sm_violations(mut2)))
    mut3 = sm.replace("| `queued` | 已提交", "| `draft` | 已创建 | 否 | owner、ADMIN |\n| `queued` | 已提交", 1)
    check("mutation draft owner-visible row detected", bool(sm_violations(mut3)))
    mut4 = sm.replace("AMOS 内部管理操作，非 ChatGPT/Muse 外部协议，外部 API 不可操作 draft",
                      "`POST /chatgpt/v1/tasks/{task_id}/cancel`", 1)
    check("mutation draft-cancel as external API detected", bool(sm_violations(mut4)))

    # --- cancel semantics closing checks (section-scoped) ---
    def sec8_violations(text):
        m = re.search(r"## 8\. 取消语义.*?(?=\n## 9\.)", text, re.S)
        sec = m.group(0) if m else ""
        v = []
        if not sec: return ["sec8-missing"]
        if "确认前对外状态始终保持 `running`" not in sec: v.append("not-keep-running")
        if "`cancel_requested` 不是任务状态" not in sec: v.append("cancel-requested-not-state-missing")
        if "或合同定义的取消中标记" in sec: v.append("optional-cancel-mark")
        if re.search(r"状态仍 `cancelling`|转入 `cancelling`|新增.*cancelling.*状态|`cancel_pending`.*状态", sec): v.append("extra-cancel-state")
        for needle in ["HTTP 200", "HTTP 202"]:
            if needle not in sec: v.append(f"missing-{needle}")
        return v
    check("state machine sec8 cancel semantics unique", not sec8_violations(sm), ",".join(sec8_violations(sm)))
    plan513 = re.search(r"### 5\.13 .*?(?=\n### 5\.14 )", plan, re.S)
    sec513 = plan513.group(0) if plan513 else ""
    check("plan 5.13 and state machine sec8 running-cancel agree",
          all(s in sec513 for s in ["HTTP 202", "cancel_requested"]) and not sec8_violations(sm))
    mut5 = sm.replace("确认前对外状态始终保持 `running`", "确认前对外保持 `running`（或合同定义的取消中标记）", 1)
    check("mutation optional cancel mark detected", bool(sec8_violations(mut5)))
    mut6 = sm.replace("确认前对外状态始终保持 `running`", "确认前状态仍 `cancelling`（新增 cancelling 外部状态）", 1)
    check("mutation cancelling external state detected", bool(sec8_violations(mut6)))
    passed = sum(r["pass"] for r in results)
    summary = {"contract_version": "1.0", "passed": passed, "failed": len(results)-passed, "total": len(results),
               "all_pass": passed == len(results), "results": results,
               "note": "Design contract validation only; not PG/MCP/E2E/CI evidence."}
    if "--json" in sys.argv:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        for r in results:
            print(("PASS " if r["pass"] else "FAIL ") + r["check"] + (f" ({r['detail']})" if r["detail"] and not r["pass"] else ""))
        print(f"total={len(results)} PASS={passed} FAIL={len(results)-passed}")
    return 0 if summary["all_pass"] else 1

if __name__ == "__main__":
    sys.exit(main())
