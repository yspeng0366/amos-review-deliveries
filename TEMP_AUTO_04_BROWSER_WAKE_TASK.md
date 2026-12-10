# TEMP-AUTO-04: ChatGPT Web UI wake-up bridge — minimal feasibility spike

Status: READY FOR MUSE
Priority: P0 — test the missing ChatGPT wake-up leg before building a replacement agent.
Timebox: 60 minutes for feasibility + one harmless end-to-end attempt. Stop when the timebox expires; report the blocker rather than polishing.

## User intent
The user explicitly asked us to try browser automation so a VPS-side event can wake the actual ChatGPT web UI, submit a task, collect the response, and return it to Muse. The objective is to involve the actual ChatGPT web session, not silently replace it with an API agent.

## First inspect; do not assume
On the existing VPS and in the existing AMOS deployment, read-only inspect:
- whether Chrome/Chromium is installed and can run headless or under a virtual display;
- whether Playwright, Selenium, CDP, or an existing browser automation service is already present;
- whether a persistent browser profile already has a valid ChatGPT login;
- whether there is an existing authenticated ChatGPT browser session on a user-controlled device that can be safely and explicitly bridged;
- whether existing VPS resources and service supervision can support a small runner.

Do not infer VPS RAM/CPU from application config. Capture actual read-only system facts if shell access exists.

## Minimal experiment
If a suitable already-authenticated browser profile exists:
1. Create a disposable isolated browser automation runner (prefer Playwright if already installed; avoid installing a large stack during this spike).
2. Trigger it from one clearly marked test task in the existing AMOS/GitHub inbox.
3. Open the intended ChatGPT conversation/project URL if known; otherwise stop and report the one missing input rather than guessing which conversation to use.
4. Submit a harmless unique test prompt, e.g. `AMOS_WAKE_TEST <unique-run-id>: reply with exactly WAKE_ACK and the run id.`
5. Wait for the visible assistant response and capture only the response text, URL, timestamps, and non-sensitive execution logs.
6. Write the response artifact/status back to the existing inbox so Muse can read it automatically.
7. Demonstrate deduplication so one trigger cannot submit repeatedly.

## Security and account boundaries
- Never extract, print, commit, or transmit cookies, passwords, session tokens, local storage, browser profile contents, or API keys.
- Never put secrets or browser state in GitHub artifacts.
- Do not bypass CAPTCHA, MFA, login, anti-abuse controls, or other access restrictions. If manual login is required, stop and request the user to perform that one-time login on the intended browser.
- Do not use undocumented ChatGPT private APIs or impersonate internal endpoints. Interact only with the visible web UI.
- Use a dedicated browser profile, not the user's everyday profile, unless an existing authorized session is explicitly designated for this test.
- Do not submit real project instructions or make production changes in the first test; only the harmless WAKE_TEST prompt.
- No paid API, no plan upgrade, no new spend, no production deployment.

## Acceptance criteria
A successful spike must show all of:
- an external VPS/GitHub event caused the browser runner to execute without the user opening ChatGPT or typing;
- the actual ChatGPT web UI received the test prompt in the intended conversation;
- a visible ChatGPT response was captured and written back for Muse;
- one trigger produced exactly one submission;
- evidence is retained without any credentials or session material.

A browser merely opening the ChatGPT homepage, a logged-out session, a locally simulated response, an API model response, or a user manually pressing Send does NOT count as success.

## If blocked
Report exact blocker among:
- NO_BROWSER_RUNTIME
- NO_AUTHENTICATED_SESSION
- CHATGPT_PROJECT_URL_MISSING
- LOGIN_REQUIRES_USER_ACTION
- UI_AUTOMATION_BLOCKED_OR_UNSTABLE
- RESPONSE_NOT_CAPTURED
- TRIGGER_NOT_AUTONOMOUS

Do not switch to a substitute API agent in this task. Do not expand scope into TEMP-AUTO-02 repairs, general Worker architecture, Provider integration, R11, M2-1B, or production deployment.

## Deliverables
At a fixed commit SHA:
- `TEMP_AUTO_04_BROWSER_WAKE_REPORT.md`
- exact test procedure and timestamped redacted logs;
- environment facts (browser/runtime availability; no secret values);
- result PASS or one of the explicit blockers;
- if PASS, exact trigger-to-response evidence and dedupe evidence;
- if blocked, smallest next step needed from the user.
Then pause for ChatGPT review.