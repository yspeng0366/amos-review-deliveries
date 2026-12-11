#!/usr/bin/env python3
"""P2 hardening: decide_action() malformed identity fields fail closed.

Rev4 review non-blocking note: a present, unhashable identity value
(e.g. task_id as a list) raised TypeError at `key in seen_keys` instead
of returning SKIP_INVALID_OR_UNPROVEN. It never fell through to EXECUTE,
but the selector must be total: any malformed identity type returns the
clean skip. RED on Rev4 validator (TypeError), green after the fix.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import validate_pointer as vp  # noqa: E402
from test_validate_pointer import pending  # noqa: E402


class MalformedIdentityFailClosed(unittest.TestCase):
    def assert_skip_invalid(self, pointer, seen=None):
        self.assertEqual(vp.decide_action(pointer, seen or set()),
                         "SKIP_INVALID_OR_UNPROVEN")

    def test_unhashable_task_id(self):
        for bad in (["x"], {"x": 1}, {"x"}):
            with self.subTest(task_id=bad):
                self.assert_skip_invalid(pending(task_id=bad))

    def test_unhashable_delivery_sha(self):
        for bad in (["a" * 40], {"sha": 1}):
            with self.subTest(delivery_sha=bad):
                self.assert_skip_invalid(pending(delivery_sha=bad))

    def test_unhashable_review_round(self):
        for bad in ([1], {"round": 1}):
            with self.subTest(review_round=bad):
                self.assert_skip_invalid(pending(review_round=bad))

    def test_wrong_identity_types(self):
        for over in ({"task_id": 123}, {"task_id": None}, {"task_id": ""},
                     {"delivery_sha": 123}, {"delivery_sha": None},
                     {"delivery_sha": ""},
                     {"review_round": "1"}, {"review_round": 1.0},
                     {"review_round": True}, {"review_round": 0},
                     {"review_round": -1}, {"review_round": 1000},
                     {"review_round": None}):
            with self.subTest(over=over):
                self.assert_skip_invalid(pending(**over))

    def test_missing_identity_fields(self):
        for field in ("task_id", "delivery_sha", "review_round"):
            p = pending()
            del p[field]
            with self.subTest(missing=field):
                self.assert_skip_invalid(p)

    def test_legal_identity_still_executes_and_replays(self):
        p = pending()
        self.assertEqual(vp.decide_action(p, set()), "EXECUTE")
        self.assertEqual(
            vp.decide_action(p, {vp.dedup_key(p)}), "SKIP_REPLAY")


if __name__ == "__main__":
    unittest.main()


def test_watcher_ref_prefix_allowlisted():
    # E2E integration: watcher/ is a delivery code dir; pointers must be
    # able to reference it (found live when the E2E drill pointer was
    # rejected PATH_NOT_ALLOWED for watcher/watcher_auto.py).
    import copy
    import json as _json
    import pathlib as _pl
    base = _json.loads((_pl.Path(__file__).parent / "examples" /
                        "valid-pending.json").read_text())
    for ref in ("watcher/watcher_auto.py", "watcher/readback_auto.py"):
        p = copy.deepcopy(base)
        p["artifact_refs"] = [ref]
        errors = vp.validate_pointer(p)
        assert not [e for e in errors if e["code"] == "PATH_NOT_ALLOWED"], errors
