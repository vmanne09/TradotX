import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import alerts
import database
import weekly_watchlist as wl


class AlertKindTests(unittest.TestCase):
    def test_classifies_log_lines(self):
        self.assertEqual(alerts.kind("Swing cycle error (will retry): timeout"), "attention")
        self.assertEqual(alerts.kind("🛑 Exit order blocked by compliance/market clock for PSX at $251.00"), "attention")
        self.assertEqual(alerts.kind("Compliant Engine Online. Polling active."), "attention")  # a restart
        self.assertEqual(alerts.kind("UPTREND FILLED: CLH 1 shs @ $295.21"), "trade")
        self.assertEqual(alerts.kind("Swing check: 40 symbols, 15 held, entries paused (market stress)"), "routine")
        self.assertEqual(alerts.kind("Stress pause ON: no new swing entries"), "routine")
        self.assertEqual(alerts.kind("Market scan: 120/6000 stocks in 900ms, 3 passed filters. Top: X +5%"), "routine")


class AlertSeenTests(unittest.TestCase):
    def setUp(self):
        self.db = mock.patch.object(database, "DB_NAME", str(Path(tempfile.mkdtemp()) / "t.db"))
        self.db.start()
        with sqlite3.connect(database.DB_NAME) as c:
            c.execute("CREATE TABLE bot_logs (id INTEGER PRIMARY KEY, timestamp TEXT, message TEXT)")
            for m in ("Swing cycle error (will retry): x", "Swing check: 40 symbols", "Clock check failed: y"):
                c.execute("INSERT INTO bot_logs (timestamp, message) VALUES (datetime('now'), ?)", (m,))

    def tearDown(self):
        self.db.stop()

    def test_unseen_counts_attention_until_marked_seen(self):
        self.assertEqual([r["message"][:5] for r in alerts.unseen()], ["Clock", "Swing"])
        alerts.mark_seen(3)
        self.assertEqual(alerts.unseen(), [])
        with sqlite3.connect(database.DB_NAME) as c:
            c.execute("INSERT INTO bot_logs (timestamp, message) VALUES (datetime('now'), 'Reversal error: z')")
        self.assertEqual(len(alerts.unseen()), 1)


def _row(sym, p_up, p_all=0.55, similar=300, tone="neutral", passed=2, n=4):
    return {"symbol": sym, "price": 10.0, "tone": tone, "status": "", "passed": passed, "n_checks": n, "missing": [],
            "zone_low": 9.0, "zone_high": 10.0, "target": 12.0, "stop": 8.0, "rr": 2.0, "live": False,
            "odds": {h: {"p_up": p_up, "p_all": p_all, "similar": similar, "independent": similar // 5,
                         "usd_position": 1.0, "median_ret": 0.01} for h in wl.HORIZONS}}


class WatchlistRankTests(unittest.TestCase):
    def test_best_odds_first_and_thin_history_left_out(self):
        model = {"rows": [_row("AAA", 0.60), _row("BBB", 0.66), _row("THIN", 0.90, similar=40), _row("CCC", 0.58)]}
        self.assertEqual([r["symbol"] for r in wl.ranked(model, "1 week")], ["BBB", "AAA", "CCC"])

    def test_bot_would_buy_includes_paused(self):
        model = {"rows": [_row("BUY", 0.55, tone="good"), _row("PAUSE", 0.60, tone="warn"), _row("NO", 0.70, tone="bad")]}
        self.assertEqual([r["symbol"] for r in wl.ranked(model, "1 week", "buy", top=0)], ["PAUSE", "BUY"])

    def test_shortlist_has_top_buys_and_near_misses(self):
        rows = [_row(f"S{i}", 0.50 + i / 1000) for i in range(30)]
        rows += [_row("NEAR", 0.40, passed=3), _row("BUY", 0.40, tone="good", passed=4)]
        syms = wl.shortlist({"rows": rows})
        self.assertIn("NEAR", syms)
        self.assertIn("BUY", syms)
        self.assertIn("S29", syms)       # best odds
        self.assertNotIn("S0", syms)     # outside the top 20 and not near a buy


if __name__ == "__main__":
    unittest.main()
