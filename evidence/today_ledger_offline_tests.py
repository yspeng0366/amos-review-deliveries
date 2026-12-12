"""Offline exactly-once ledger simulation for Today single-marker verification.
Pure in-memory; no network, account, or secret involved."""
import unittest

class Ledger:
    def __init__(self):
        self.rows = {}  # idempotency_key -> dict
    def prepare(self, key, marker):
        if key in self.rows:
            return "duplicate_suppressed"
        self.rows[key] = {"marker": marker, "state": "prepared", "receipt": None, "reply": None}
        return "prepared"
    def send(self, key, receipt):
        row = self.rows.get(key)
        if row is None:
            return "rejected_unregistered"
        if row["state"] != "prepared":
            return "duplicate_suppressed"
        if receipt is None:  # response lost
            row["state"] = "unknown"
            return "unknown_no_resend"
        row["receipt"] = receipt
        row["state"] = "sent"
        return "sent"
    def reply(self, key, text, late=False):
        row = self.rows.get(key)
        if row is None or late:
            return "not_accepted"
        if row["state"] != "sent":
            return "not_accepted"
        # Byte-for-byte exact comparison: no trimming or normalization.
        # Preserve the received value verbatim for evidence.
        row["reply"] = text
        if text != row["marker"]:
            row["state"] = "unknown"
            return "unknown_marker_mismatch"
        row["state"] = "succeeded"
        return "succeeded"
    def reconcile(self, key):
        row = self.rows.get(key)
        if row is None:
            return "missing"
        if row["state"] == "succeeded" and row["receipt"] and row["reply"] == row["marker"]:
            return "reconciled"
        if row["state"] in ("prepared", "sent"):
            return "partial"
        return row["state"]

class TestLedger(unittest.TestCase):
    def test_happy_path(self):
        l = Ledger(); l.prepare("k1", "AMOS-TODAY-X1")
        self.assertEqual(l.send("k1", "r1"), "sent")
        self.assertEqual(l.reply("k1", "AMOS-TODAY-X1"), "succeeded")
        self.assertEqual(l.reconcile("k1"), "reconciled")
    def test_duplicate_key_suppressed(self):
        l = Ledger(); l.prepare("k1", "M")
        self.assertEqual(l.prepare("k1", "M"), "duplicate_suppressed")
        l.send("k1", "r")
        self.assertEqual(l.send("k1", "r2"), "duplicate_suppressed")
    def test_lost_response_unknown_no_resend(self):
        l = Ledger(); l.prepare("k1", "M")
        self.assertEqual(l.send("k1", None), "unknown_no_resend")
        self.assertEqual(l.send("k1", "r"), "duplicate_suppressed")
        self.assertEqual(l.reconcile("k1"), "unknown")
    def test_marker_mismatch_unknown(self):
        l = Ledger(); l.prepare("k1", "M1"); l.send("k1", "r")
        self.assertEqual(l.reply("k1", "M2"), "unknown_marker_mismatch")
    def test_unregistered_send_rejected(self):
        self.assertEqual(Ledger().send("nope", "r"), "rejected_unregistered")
    def test_late_reply_not_accepted(self):
        l = Ledger(); l.prepare("k1", "M"); l.send("k1", "r")
        self.assertEqual(l.reply("k1", "M", late=True), "not_accepted")
        self.assertEqual(l.reconcile("k1"), "partial")
    def test_leading_whitespace_rejected(self):
        l = Ledger(); l.prepare("k1", "AMOS-TODAY-X1"); l.send("k1", "r")
        self.assertEqual(l.reply("k1", " AMOS-TODAY-X1"), "unknown_marker_mismatch")
        self.assertEqual(l.reconcile("k1"), "unknown")
        self.assertEqual(l.rows["k1"]["reply"], " AMOS-TODAY-X1")
    def test_trailing_whitespace_rejected(self):
        l = Ledger(); l.prepare("k1", "AMOS-TODAY-X1"); l.send("k1", "r")
        self.assertEqual(l.reply("k1", "AMOS-TODAY-X1 "), "unknown_marker_mismatch")
        self.assertEqual(l.reconcile("k1"), "unknown")
    def test_both_whitespace_and_newline_tab_rejected(self):
        for variant in (" AMOS-TODAY-X1 ", "\nAMOS-TODAY-X1", "AMOS-TODAY-X1\t", "\u00a0AMOS-TODAY-X1"):
            l = Ledger(); l.prepare("k1", "AMOS-TODAY-X1"); l.send("k1", "r")
            self.assertEqual(l.reply("k1", variant), "unknown_marker_mismatch", repr(variant))
            self.assertNotEqual(l.reconcile("k1"), "reconciled")
    def test_partial_when_reply_missing(self):
        l = Ledger(); l.prepare("k1", "M"); l.send("k1", "r")
        self.assertEqual(l.reconcile("k1"), "partial")

if __name__ == "__main__":
    unittest.main(verbosity=2)
