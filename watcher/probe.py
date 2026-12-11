#!/usr/bin/env python3
"""ChatGPT runner 探针：进程/CDP/登录态三查，状态落 status.json，状态变化写 alerts.log。
state: logged_in | logged_out | dead | unknown
退出码: 0=logged_in, 2=logged_out/dead(报警), 3=unknown
"""
import json, os, subprocess, sys, time, urllib.request

BASE = "/opt/chatgpt-runner"
STATUS = f"{BASE}/status.json"
ALERTS = f"{BASE}/alerts.log"

def check():
    # 1) 进程
    r = subprocess.run(["pgrep", "-f", "profile2"], capture_output=True, text=True)
    if r.returncode != 0:
        return "dead", "chrome process not found"
    # 2) CDP
    try:
        tabs = json.load(urllib.request.urlopen("http://127.0.0.1:9222/json/list", timeout=5))
    except Exception as e:
        return "dead", f"cdp unreachable: {e}"
    pages = [t for t in tabs if t.get("type") == "page"]
    if not pages:
        return "unknown", "no page tab"
    # 3) 登录态：经 CDP 只读 DOM（composer 在=已登录；登录按钮在=未登录）
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp("http://127.0.0.1:9222")
            ctx = browser.contexts[0]
            page = next((p for p in ctx.pages if "chatgpt.com" in p.url), ctx.pages[0])
            url = page.url
            if "auth" in url or "login" in url:
                return "logged_out", f"auth page: {url}"
            has_composer = page.locator("#prompt-textarea, [data-testid='composer'], div[contenteditable='true'][aria-label='Ask ChatGPT']").count() > 0
            has_login = page.locator("button:has-text('Log in'), a:has-text('Log in')").count() > 0
            # project page has no composer; logged-in app shell = nav + New chat
            has_shell = page.locator("nav").count() > 0 and page.locator("button:has-text('New chat')").count() > 0
            if (has_composer or has_shell) and not has_login:
                return "logged_in", url
            if has_login:
                return "logged_out", url
            return "unknown", f"no composer/login marker: {url}"
    except Exception as e:
        return "unknown", f"dom check failed: {e}"

def main():
    state, detail = check()
    prev = {}
    if os.path.exists(STATUS):
        try: prev = json.load(open(STATUS))
        except Exception: pass
    now = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    rec = {"ts": now, "state": state, "detail": detail,
           "since": prev.get("since", now) if prev.get("state") == state else now}
    with open(STATUS, "w") as f: json.dump(rec, f, ensure_ascii=False, indent=1)
    # P2: also publish the six-state heartbeat (runner_state vocabulary).
    # Busy is owned by runner_p2 during a send; probe only refines idle /
    # login_required / offline / degraded, so never overwrite a fresh busy.
    try:
        sys.path.insert(0, BASE)
        from runner_state import heartbeat_state, write_heartbeat
        hb_path = f"{BASE}/heartbeat.json"
        busy = False
        if os.path.exists(hb_path):
            try:
                hb = json.load(open(hb_path))
                busy = hb.get("state") == "busy"
            except Exception:
                busy = False
        if not busy:
            write_heartbeat(hb_path, heartbeat_state(state),
                            detail=f"probe: {state}")
    except Exception as e:
        with open(ALERTS, "a") as f:
            f.write(f"{now} HEARTBEAT_WRITE_FAILED: {e}\n")
    if prev.get("state") and prev["state"] != state:
        with open(ALERTS, "a") as f:
            f.write(f"{now} STATE {prev['state']} -> {state}: {detail}\n")
    print(json.dumps(rec, ensure_ascii=False))
    sys.exit(0 if state == "logged_in" else 2 if state in ("logged_out", "dead") else 3)

if __name__ == "__main__":
    main()
