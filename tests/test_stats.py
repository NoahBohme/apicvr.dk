"""Stats DB: background logging, WAL, cheap public counters.

Run with: python -m unittest discover tests
"""
import os
import sqlite3
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone

_tmp = tempfile.TemporaryDirectory()
os.environ["STATS_DB_PATH"] = os.path.join(_tmp.name, "stats.db")

from modules import stats  # noqa: E402


def _rows(sql, params=()):
    conn = sqlite3.connect(stats.DB_PATH)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


class StatsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stats.init_db()

    def setUp(self):
        conn = sqlite3.connect(stats.DB_PATH)
        with conn:
            conn.execute("DELETE FROM request_log")
            conn.execute("DELETE FROM caller_domains")
        conn.close()
        stats._public_stats_cache.update(at=0.0, data=None)
        stats._dashboard_cache.update(at=0.0, data=None)

    def _wait_written(self, n):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if _rows("SELECT COUNT(*) FROM request_log")[0][0] >= n:
                return
            time.sleep(0.05)
        self.fail("background writer did not write the rows")

    def test_wal_enabled(self):
        self.assertEqual(_rows("PRAGMA journal_mode")[0][0], "wal")

    def test_log_request_is_written_in_background(self):
        for i in range(50):
            stats.log_request("GET", f"/api/v1/{i}", 200, 1.234, ip="1.2.3.4",
                              referer="https://shop.example.com/page", origin=None)
        stats.log_request("GET", "/api/v1/x", 404, 2.0, origin="https://other.example.org")
        stats.log_request("GET", "/", 200, 2.0)
        self._wait_written(52)
        row = _rows("SELECT method, path, status_code, response_time_ms, ip, referer, domain "
                    "FROM request_log ORDER BY id LIMIT 1")[0]
        self.assertEqual(row, ("GET", "/api/v1/0", 200, 1.23, "1.2.3.4",
                               "https://shop.example.com/page", "shop.example.com"))
        domains = dict(_rows("SELECT domain, count FROM caller_domains"))
        self.assertEqual(domains, {"shop.example.com": 50, "other.example.org": 1})

    def test_caller_domain_counts_accumulate_across_batches(self):
        stats.log_request("GET", "/a", 200, 1.0, referer="https://a.example/")
        self._wait_written(1)
        stats.log_request("GET", "/b", 200, 1.0, referer="https://a.example/")
        self._wait_written(2)
        self.assertEqual(_rows("SELECT count FROM caller_domains WHERE domain='a.example'")[0][0], 2)

    def test_log_request_never_blocks_when_queue_full(self):
        orig = stats._log_queue
        stats._log_queue = stats.queue.Queue(maxsize=1)
        try:
            dropped = stats._dropped
            start = time.perf_counter()
            for _ in range(100):
                stats.log_request("GET", "/", 200, 1.0)
            self.assertLess(time.perf_counter() - start, 0.5)
            self.assertGreater(stats._dropped, dropped)
        finally:
            stats._log_queue = orig

    def test_public_stats_counts_match_exact_counts(self):
        now = datetime.now(timezone.utc)
        rows = []
        for days_ago in (60, 40, 29, 10, 1, 0, 0):
            ts = (now - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S")
            rows.append((ts, "GET", "/", 200, 1.0, None, None, None))
        conn = sqlite3.connect(stats.DB_PATH)
        stats._write_batch(conn, rows)
        conn.close()
        data = stats.get_public_stats()
        month_ago = (now - timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
        today = now.strftime("%Y-%m-%d")
        self.assertEqual(data["last_30d"], _rows("SELECT COUNT(*) FROM request_log WHERE timestamp >= ?", (month_ago,))[0][0])
        self.assertEqual(data["today"], _rows("SELECT COUNT(*) FROM request_log WHERE timestamp >= ?", (today,))[0][0])
        self.assertEqual(data["total"], _rows("SELECT MAX(id) FROM request_log")[0][0])
        self.assertEqual(data["since"], rows[0][0][:10])

    def test_public_stats_empty_db(self):
        data = stats.get_public_stats()
        self.assertEqual((data["total"], data["last_30d"], data["today"], data["since"]), (0, 0, 0, None))

    def test_dashboard_still_works(self):
        stats.log_request("GET", "/api/v1/1", 200, 1.0, ip="9.9.9.9", referer="https://d.example/")
        stats.flush()
        self._wait_written(1)
        data = stats.get_stats()
        self.assertEqual(data["today"], 1)
        self.assertEqual(data["caller_domains"][0]["domain"], "d.example")
        self.assertEqual(stats.get_domain_requests("d.example")["requests"][0]["ip"], "9.9.9.9")


if __name__ == "__main__":
    unittest.main()
