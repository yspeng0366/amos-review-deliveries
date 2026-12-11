#!/usr/bin/env python3
"""Send a minimal pointer in the resident Chrome's ChatGPT conversation
via CDP and wait for the visible reply. Zero-cost formal channel, P2.

Repo copy of the cloud runner script (deployed to /opt/chatgpt-runner/).
CLI compat: send_pointer.py <url> <text>  -> prints reply tail, exit 0;
exit 4 on reply timeout. As a library, send_and_wait() reports the two
UI milestones the ledger needs, in order:

  on_submitted()  -- after Enter, once the composer has cleared (the
                     message left the input box). Called exactly once.
  return value    -- reply text once generation stopped and the page
                     text is stable across polls.

It never reads cookies/tokens/storage; login state is the resident
profile's, established by the user. If the composer never appears
(logged out / structure changed) it raises before any submission.
"""
import sys
import time

CDP_URL = "http://127.0.0.1:9222"
COMPOSER = ("div[contenteditable=true][aria-label=\"Ask ChatGPT\"], "
            "#prompt-textarea")


class ReplyStability:
    """Stable-reply判定 on the page-text TAIL, not total length.

    The conversation list is virtualized: body length can shrink while
    a reply renders (observed 2026-12-11 final round: reply completed
    and committed, but len(body) never exceeded the pre-send length,
    so the old length gate timed out after 600s). A reply counts as
    stable when the tail differs from the pre-send tail, no
    generation marker is present, and the tail is unchanged across
    `needed` consecutive polls."""

    def __init__(self, before_tail, needed=3):
        self.before_tail = before_tail
        self.needed = needed
        self.last = None
        self.stable = 0

    def feed(self, body_text):
        if "Stop generating" in body_text or "停止生成" in body_text:
            self.last, self.stable = None, 0
            return False
        tail = body_text[-4000:]
        if tail == self.before_tail:
            return False
        if tail == self.last:
            self.stable += 1
        else:
            self.last, self.stable = tail, 1
        return self.stable >= self.needed


class SubmissionUnconfirmed(RuntimeError):
    """Enter was pressed but the composer never cleared: the message may
    or may not have been submitted. Caller must fail closed
    (SUBMISSION_UNKNOWN), never auto-resend."""


def send_and_wait(url, text, *, on_submitted=None, reply_timeout=600,
                  cdp_url=CDP_URL):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(cdp_url)
        ctx = browser.contexts[0]
        page = next((p for p in ctx.pages if "chatgpt.com" in p.url),
                    ctx.pages[0])
        if page.url != url:
            page.goto(url, timeout=60000)
            page.wait_for_timeout(6000)
        comp = page.locator(COMPOSER)
        comp.first.wait_for(timeout=30000)

        def body():
            return page.evaluate("document.body.innerText")

        before_tail = body()[-4000:]
        comp.first.click()
        comp.first.fill(text)
        page.wait_for_timeout(800)
        page.keyboard.press("Enter")
        # Submission confirmation: composer clears once the UI accepts
        # the message. Poll briefly; generation markers also confirm.
        submitted = False
        for _ in range(20):
            page.wait_for_timeout(500)
            try:
                current = comp.first.inner_text().strip()
            except Exception:
                current = ""
            cur = body()
            if not current or "Stop generating" in cur \
                    or "停止生成" in cur:
                submitted = True
                break
        if not submitted:
            raise SubmissionUnconfirmed(
                "composer did not clear after Enter")
        if on_submitted is not None:
            on_submitted()
        deadline = time.time() + reply_timeout
        tracker = ReplyStability(before_tail)
        last = ""
        while time.time() < deadline:
            page.wait_for_timeout(3000)
            last = body()
            if tracker.feed(last):
                return last[-8000:]
        raise TimeoutError(f"reply timeout; last tail: {last[-2000:]}")


def main(argv):
    url, text = argv[1], argv[2]
    try:
        print(send_and_wait(url, text))
        return 0
    except TimeoutError as exc:
        print(f"TIMEOUT {exc}")
        return 4


if __name__ == "__main__":
    sys.exit(main(sys.argv))
