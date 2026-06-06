import os
import sqlite3
import unittest

import database


class DatabaseSchemaTests(unittest.TestCase):
    def setUp(self):
        self.db_path = "tradotx_test.db"
        if os.path.exists(self.db_path):
            os.remove(self.db_path)
        database.DB_NAME = self.db_path

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def test_initialize_database_creates_live_loop_tables(self):
        database.initialize_database()

        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('trades', 'watchlist_proposals', 'live_prices', 'bot_logs')")
        names = {row[0] for row in cur.fetchall()}
        conn.close()

        self.assertTrue({"trades", "watchlist_proposals", "live_prices", "bot_logs"}.issubset(names))


if __name__ == "__main__":
    unittest.main()
