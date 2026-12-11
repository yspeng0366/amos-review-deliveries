import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from send_pointer import ReplyStability  # noqa: E402


class TestReplyStability(unittest.TestCase):
    def test_shrinking_body_still_stable(self):
        # 2026-12-11 final round: virtualized list shrank body length
        # while reply rendered; tail-based判定 must still succeed.
        t = ReplyStability("old tail " * 500)
        body = "short new reply tail"
        self.assertFalse(t.feed(body))
        self.assertFalse(t.feed(body))
        self.assertTrue(t.feed(body))

    def test_unchanged_tail_never_stable(self):
        t = ReplyStability("same")
        for _ in range(5):
            self.assertFalse(t.feed("same"))

    def test_generation_marker_resets(self):
        t = ReplyStability("before")
        self.assertFalse(t.feed("reply Stop generating"))
        self.assertFalse(t.feed("reply"))
        self.assertFalse(t.feed("reply"))
        self.assertTrue(t.feed("reply"))

    def test_growing_reply_resets_count(self):
        t = ReplyStability("before")
        self.assertFalse(t.feed("reply a"))
        self.assertFalse(t.feed("reply ab"))
        self.assertFalse(t.feed("reply ab"))
        self.assertTrue(t.feed("reply ab"))


if __name__ == "__main__":
    unittest.main()
