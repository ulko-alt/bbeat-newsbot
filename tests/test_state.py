import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from newsbot.state import (
    KST,
    StateStore,
    due_slot,
    empty_state,
    mark_slot_sent,
    prune_state,
)

TIMES = ("08:30", "17:30")


def kst(month, day, hour, minute):
    return datetime(2026, month, day, hour, minute, tzinfo=KST)


class DueSlotTest(unittest.TestCase):
    def test_latest_slot_already_sent_is_not_due(self):
        self.assertIsNone(due_slot(kst(12, 2, 7, 7), TIMES, ["2026-12-01T17:30"]))

    def test_yesterday_evening_due_when_not_sent(self):
        self.assertEqual(due_slot(kst(12, 2, 7, 7), TIMES, []), kst(12, 1, 17, 30))

    def test_0829_falls_back_to_yesterday_evening(self):
        self.assertEqual(due_slot(kst(12, 2, 8, 29), TIMES, []), kst(12, 1, 17, 30))
        self.assertIsNone(due_slot(kst(12, 2, 8, 29), TIMES, ["2026-12-01T17:30"]))

    def test_0837_morning_slot_due(self):
        self.assertEqual(due_slot(kst(12, 2, 8, 37), TIMES, []), kst(12, 2, 8, 30))

    def test_after_marking_sent_not_due(self):
        state = empty_state()
        slot = due_slot(kst(12, 2, 8, 37), TIMES, state["digest_sent"])
        mark_slot_sent(state, slot)
        self.assertEqual(state["digest_sent"], ["2026-12-02T08:30"])
        self.assertIsNone(due_slot(kst(12, 2, 8, 37), TIMES, state["digest_sent"]))

    def test_1737_evening_slot_due(self):
        self.assertEqual(due_slot(kst(12, 2, 17, 37), TIMES, ["2026-12-02T08:30"]), kst(12, 2, 17, 30))

    def test_0010_falls_back_to_yesterday_evening(self):
        self.assertEqual(due_slot(kst(12, 2, 0, 10), TIMES, []), kst(12, 1, 17, 30))

    def test_digest_sent_keeps_last_ten(self):
        state = empty_state()
        for d in range(1, 13):
            mark_slot_sent(state, kst(11, d, 8, 30))
        self.assertEqual(len(state["digest_sent"]), 10)
        self.assertEqual(state["digest_sent"][-1], "2026-11-12T08:30")


class StateStoreTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "seen.json"
        self.now = datetime(2026, 12, 2, 0, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self._tmp.cleanup()

    def test_unchanged_and_fresh_does_not_write(self):
        state = empty_state()
        state["saved_at"] = (self.now - timedelta(days=1)).isoformat()
        store = StateStore(self.path, state)
        self.assertFalse(store.save(state, self.now))
        self.assertFalse(self.path.exists())

    def test_changed_content_sets_saved_at(self):
        state = empty_state()
        store = StateStore(self.path, state)
        state["seen_urls"]["h"] = self.now.isoformat()
        self.assertTrue(store.save(state, self.now))
        self.assertEqual(state["saved_at"], self.now.isoformat())
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["seen_urls"], {"h": self.now.isoformat()})

    def test_keepalive_writes_when_saved_at_is_old(self):
        state = empty_state()
        state["saved_at"] = (self.now - timedelta(days=40)).isoformat()
        store = StateStore(self.path, state)
        self.assertTrue(store.save(state, self.now))
        self.assertEqual(state["saved_at"], self.now.isoformat())

    def test_prune_drops_old_entries(self):
        state = empty_state()
        old = (self.now - timedelta(days=8)).isoformat()
        new = (self.now - timedelta(days=1)).isoformat()
        state["seen_urls"] = {"old": old, "new": new}
        state["stories"] = [
            {"id": "a", "first_seen": old},
            {"id": "b", "first_seen": new},
        ]
        prune_state(state, self.now, 7)
        self.assertEqual(list(state["seen_urls"]), ["new"])
        self.assertEqual([s["id"] for s in state["stories"]], ["b"])


if __name__ == "__main__":
    unittest.main()
