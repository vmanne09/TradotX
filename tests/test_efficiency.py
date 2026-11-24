import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import config
import momentum
import paths


class DataLocationTests(unittest.TestCase):
    def test_relative_db_name_goes_to_data_dir(self):
        with mock.patch.dict(os.environ, {"TRADOTX_DB_NAME": "x.db"}):
            self.assertEqual(Path(paths.db_path()), paths.DATA_DIR / "x.db")

    def test_absolute_db_name_is_kept(self):
        target = str(Path(tempfile.gettempdir()) / "abs.db")
        with mock.patch.dict(os.environ, {"TRADOTX_DB_NAME": target}):
            self.assertEqual(paths.db_path(), target)

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_windows_data_lives_outside_the_repo(self):
        if os.getenv("TRADOTX_DATA_DIR"):
            self.skipTest("overridden")
        self.assertNotIn(str(paths.REPO), str(paths.DATA_DIR))


class EVFilterSkipTests(unittest.TestCase):
    def _filter_with(self, evs):
        tmp = Path(tempfile.mkdtemp()) / "m.json"
        tmp.write_text(json.dumps({"edges": {}, "k": 25, "overall_ev": min(evs), "trades": 100,
                                   "buckets": {str(i): {"ev": e, "n": 50} for i, e in enumerate(evs)}}))
        f = momentum.EVFilter()
        f.PATH = tmp
        return f

    def test_all_negative_buckets_block_everything(self):
        with mock.patch.object(config, "MOMENTUM_EV_FILTER", True):
            self.assertFalse(self._filter_with([-0.004, -0.001]).any_allowed())

    def test_one_positive_bucket_keeps_scanning(self):
        with mock.patch.object(config, "MOMENTUM_EV_FILTER", True):
            self.assertTrue(self._filter_with([-0.004, config.MOMENTUM_MIN_EV_PCT + 0.001]).any_allowed())

    def test_filter_off_always_allows(self):
        with mock.patch.object(config, "MOMENTUM_EV_FILTER", False):
            self.assertTrue(self._filter_with([-0.01]).any_allowed())


class PacingAndLoggingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import main
        cls.main = main

    def _clock(self, hhmm: str, is_open=True):
        et = timezone(timedelta(hours=-5))
        now = datetime(2026, 11, 24, int(hhmm[:2]), int(hhmm[3:]), tzinfo=et)
        return SimpleNamespace(is_open=is_open, timestamp=now, next_open=now + timedelta(hours=20),
                               next_close=now + timedelta(hours=3))

    def test_fast_ticks_only_when_momentum_can_trade(self):
        clock = self._clock("09:45")
        active = SimpleNamespace(can_trade=lambda: True)
        blocked = SimpleNamespace(can_trade=lambda: False)
        self.assertEqual(self.main.next_sleep(clock, active), config.MOMENTUM_TICK_SEC)
        self.assertEqual(self.main.next_sleep(clock, blocked), config.MOMENTUM_IDLE_TICK_SEC)

    def test_pulse_logged_once_per_hour_unless_state_changes(self):
        logged = []
        self.main.PULSE_STATE.update(hour=None, summary=None)
        with mock.patch.object(self.main, "log_bot_activity", logged.append):
            for _ in range(5):
                self.main._log_pulse("Swing check: entries open")
            self.main._log_pulse("Swing check: entries paused (market stress)")
        self.assertEqual(len(logged), 2)


if __name__ == "__main__":
    unittest.main()
