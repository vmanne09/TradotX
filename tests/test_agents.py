import tempfile
import unittest
from pathlib import Path
from unittest import mock

import agents
import agents_view
import database


class AgentBoardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.db = mock.patch.object(database, "DB_NAME", str(self.tmp / "t.db"))
        self.db.start()

    def tearDown(self):
        self.db.stop()

    def test_snapshot_lists_every_agent_in_order_even_before_reports(self):
        rows = agents.snapshot(now=1000.0)
        self.assertEqual([r["agent"] for r in rows], [k for k, _, _ in agents.AGENTS])
        self.assertTrue(all(r["stale"] for r in rows))

    def test_publish_keeps_one_row_per_agent_with_its_top_pick(self):
        agents.publish("momentum", "hunting", "nothing yet", now=1000.0)
        agents.publish("momentum", "ready", "3 pass", {"symbol": "ABC", "setup": "Top gapper", "metric": "+12%"},
                       holding=1, now=1010.0)
        m = next(r for r in agents.snapshot(now=1020.0) if r["agent"] == "momentum")
        self.assertEqual((m["state"], m["symbol"], m["holding"], m["stale"]), ("ready", "ABC", 1, False))
        self.assertAlmostEqual(m["age"], 10.0)
        stale = next(r for r in agents.snapshot(now=1010.0 + agents.STALE_SEC + 1) if r["agent"] == "momentum")
        self.assertTrue(stale["stale"])

    def test_manager_row_is_not_an_agent_card(self):
        agents.publish("manager", "ready", extra={"entries_open": True, "risk_mode": "normal"})
        self.assertNotIn("manager", [r["agent"] for r in agents.snapshot()])
        self.assertEqual(agents.manager()["risk_mode"], "normal")

    def test_best_swing_picks_the_strongest_volume(self):
        self.assertIsNone(agents.best_swing([]))
        pick = agents.best_swing([
            {"symbol": "AAA", "price": 10.0, "rsi": 50.0, "rvol": 1.3, "regime": "bull"},
            {"symbol": "BBB", "price": 20.0, "rsi": 55.0, "rvol": 2.1, "regime": "chop"}])
        self.assertEqual(pick["symbol"], "BBB")
        self.assertIn("2.1×", pick["metric"])

    def test_card_shows_only_the_single_top_pick_and_escapes_text(self):
        agents.publish("swing", "ready", "<b>1 passes</b>", {"symbol": "XYZ", "setup": "s", "metric": "m"})
        card = agents_view._card(next(r for r in agents.snapshot() if r["agent"] == "swing"))
        self.assertEqual(card.count('class="tx-agent-tkr"'), 1)
        self.assertIn("XYZ", card)
        self.assertNotIn("<b>1 passes</b>", card)
        empty = agents_view._card(next(r for r in agents.snapshot() if r["agent"] == "crypto"))
        self.assertIn("No setup right now", empty)


if __name__ == "__main__":
    unittest.main()
