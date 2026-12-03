import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import pandas as pd

import database
import lookup_cache


def _payload(close=100.0):
    a = {"close": close, "zone_low": 95.0, "zone_high": 100.0, "target": 120.0, "stop": 90.0, "tone": "neutral",
         "checks": [("RSI in buy band", True, "x"), ("Volume participation", False, "y")],
         "chart": pd.DataFrame({"close": [1.0, 2.0]})}
    return {"a": a, "odds": {"ok": False, "reason": "test"}}


class LookupCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.db = mock.patch.object(database, "DB_NAME", str(self.tmp / "t.db"))
        self.db.start()
        self.now = datetime(2026, 11, 25, 15, 0, tzinfo=timezone.utc)  # 10:00 ET Wednesday

    def tearDown(self):
        self.db.stop()

    def test_hit_until_next_open_then_miss(self):
        until = self.now + timedelta(hours=23, minutes=30)
        lookup_cache.put("NVDA", _payload(), until, now=self.now)
        hit = lookup_cache.get("NVDA", now=self.now + timedelta(hours=5))
        self.assertEqual(hit["a"]["close"], 100.0)
        self.assertEqual(hit["a"]["chart"]["close"].tolist(), [1.0, 2.0])
        self.assertIsNone(lookup_cache.get("NVDA", now=until))
        self.assertIsNone(lookup_cache.get("AAPL", now=self.now))

    def test_recent_orders_by_last_search_and_keeps_levels(self):
        until = self.now + timedelta(days=1)
        lookup_cache.put("AAA", _payload(10), until, now=self.now)
        lookup_cache.put("BBB", _payload(20), until, now=self.now + timedelta(minutes=1))
        lookup_cache.get("AAA", now=self.now + timedelta(minutes=2))  # searched again from cache
        rows = lookup_cache.recent()
        self.assertEqual([r["symbol"] for r in rows], ["AAA", "BBB"])
        self.assertEqual(rows[0]["checks"], [["RSI in buy band", True], ["Volume participation", False]])
        self.assertEqual(lookup_cache.checks_glyphs(rows[0]["checks"]), "✓✗")

    def test_next_refresh_is_the_next_945_snapshot(self):
        wed_after_close = datetime(2026, 11, 25, 22, 0, tzinfo=timezone.utc)  # 17:00 ET
        self.assertEqual(lookup_cache.next_refresh("2026-11-27T09:30:00-05:00", now=wed_after_close),
                         datetime(2026, 11, 27, 14, 45, tzinfo=timezone.utc))  # Fri 9:45 ET (Thu holiday)
        fri_after_open = datetime(2026, 11, 27, 16, 0, tzinfo=timezone.utc)
        self.assertEqual(lookup_cache.next_refresh(None, now=fri_after_open),
                         datetime(2026, 11, 30, 14, 45, tzinfo=timezone.utc))  # Monday 9:45 ET
        wed_pre_market = datetime(2026, 11, 25, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(lookup_cache.next_refresh(None, now=wed_pre_market),
                         datetime(2026, 11, 25, 14, 45, tzinfo=timezone.utc))
        # Searched at 9:35 with the market open: goes stale at today's 9:45 snapshot, not tomorrow's.
        wed_0935 = datetime(2026, 11, 25, 14, 35, tzinfo=timezone.utc)
        self.assertEqual(lookup_cache.next_refresh("2026-11-27T09:30:00-05:00", is_open=True, now=wed_0935),
                         datetime(2026, 11, 25, 14, 45, tzinfo=timezone.utc))
        # Searched at 9:50, after the snapshot: good until the next session's 9:45.
        wed_0950 = datetime(2026, 11, 25, 14, 50, tzinfo=timezone.utc)
        self.assertEqual(lookup_cache.next_refresh("2026-11-27T09:30:00-05:00", is_open=True, now=wed_0950),
                         datetime(2026, 11, 27, 14, 45, tzinfo=timezone.utc))

    def test_snapshot_refresh_keeps_list_order(self):
        until = self.now + timedelta(days=1)
        lookup_cache.put("AAA", _payload(10), until, now=self.now)
        lookup_cache.put("BBB", _payload(20), until, now=self.now + timedelta(minutes=1))
        lookup_cache.put("AAA", _payload(11), until, now=self.now + timedelta(minutes=5), keep_search=True)
        rows = lookup_cache.recent()
        self.assertEqual([r["symbol"] for r in rows], ["BBB", "AAA"])  # AAA didn't jump to the top
        self.assertEqual(rows[1]["close"], 11)
        self.assertEqual(rows[1]["computed_at"], (self.now + timedelta(minutes=5)).isoformat())

    def test_short_price(self):
        self.assertEqual([lookup_cache.short_price(x) for x in (1234.5, 187.4, 42.46, 3.171)],
                         ["$1,234", "$187", "$42.5", "$3.17"])

    def test_empty_database(self):
        self.assertEqual(lookup_cache.recent(), [])
        self.assertIsNone(lookup_cache.get("NVDA"))


if __name__ == "__main__":
    unittest.main()
