"""Company pages are indexable, persons stay out of the indexable HTML."""
import os
import sys
import tempfile
import unittest
import urllib.robotparser
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_tmp = tempfile.TemporaryDirectory()
os.environ.setdefault("STATS_DB_PATH", os.path.join(_tmp.name, "stats.db"))
os.environ["OAK_DB_PATH"] = os.path.join(_tmp.name, "oak.db")
os.environ["OAK_SYNC"] = "0"

import anyio  # noqa: E402
import anyio.from_thread  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

if not hasattr(anyio, "start_blocking_portal"):
    anyio.start_blocking_portal = anyio.from_thread.start_blocking_portal

from app.main import app  # noqa: E402


async def served_app(scope, receive, send):
    # Starlette 0.19's test client breaks BaseHTTPMiddleware with this extension.
    scope.pop("extensions", None)
    await app(scope, receive, send)

PERSON = {"role": "Direktør", "name": "Hemmelig Person", "address": "Hemmelighedsvej 1",
          "zipcode": 2100, "city": "København Ø", "startdate": "2020-01-01"}
INFO = {"vat": 11111111, "name": "Eksempel ApS", "protected": False, "companydesc": "Anpartsselskab",
        "p_units": [], "direktion": [PERSON], "fuldt_ansvarlige": [], "ejere": []}


class CompanyIndexingTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(served_app)

    def get(self, url, info, quarantine=None):
        with mock.patch("app.main.search_cvr_api", return_value=info), \
                mock.patch("app.main.konkurskarantaene_web.company_tag", return_value=quarantine):
            return self.client.get(url)

    def test_robots_allows_companies_and_blocks_api(self):
        parser = urllib.robotparser.RobotFileParser()
        parser.parse(self.client.get("/robots.txt").text.splitlines())
        for path in ("/da/virksomhed/44297132", "/en/company/44297132", "/konkurskarantaene"):
            self.assertTrue(parser.can_fetch("Googlebot", path), path)
        for path in ("/api/v1/44297132", "/api/v1/44297132/direktion-og-ansvarlig", "/da/search/", "/stats"):
            self.assertFalse(parser.can_fetch("Googlebot", path), path)
        self.assertIn("Sitemap: https://apicvr.dk/sitemap.xml", self.client.get("/robots.txt").text)

    def test_plain_company_is_indexable_without_persons(self):
        for url, lang in (("/da/virksomhed/11111111", "da"), ("/en/company/11111111", "en")):
            response = self.get(url, dict(INFO))
            self.assertEqual(response.status_code, 200)
            self.assertIn('content="index, follow', response.text)
            self.assertNotIn("x-robots-tag", response.headers)
            self.assertIn('rel="canonical"', response.text)
            self.assertIn('hreflang="da" href="https://apicvr.dk/da/virksomhed/11111111"', response.text)
            self.assertIn('hreflang="en" href="https://apicvr.dk/en/company/11111111"', response.text)
            self.assertNotIn("Hemmelig Person", response.text)
            self.assertNotIn("Hemmelighedsvej", response.text)

    def test_canonical_points_at_own_language(self):
        da = self.get("/da/virksomhed/11111111", dict(INFO)).text
        en = self.get("/en/company/11111111", dict(INFO)).text
        self.assertIn('rel="canonical" href="https://apicvr.dk/da/virksomhed/11111111"', da)
        self.assertIn('rel="canonical" href="https://apicvr.dk/en/company/11111111"', en)

    def test_person_related_pages_stay_noindex(self):
        cases = {
            "protected": (dict(INFO, protected=True), None),
            "sole proprietor": (dict(INFO, companydesc="Enkeltmandsvirksomhed"), None),
            "quarantine": (dict(INFO), [{"navn": "Hemmelig Person"}]),
        }
        for name, (info, quarantine) in cases.items():
            response = self.get("/da/virksomhed/11111111", info, quarantine)
            self.assertIn('<meta name="robots" content="noindex">', response.text, name)
            self.assertEqual(response.headers["x-robots-tag"], "noindex", name)
            self.assertNotIn('rel="canonical"', response.text, name)

    def test_errors_are_real_status_codes_and_noindex(self):
        response = self.get("/da/virksomhed/00000001", {"error": "NOT_FOUND", "status": 404, "message": None})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.headers["x-robots-tag"], "noindex")
        response = self.client.get("/da/virksomhed/abc")
        self.assertEqual(response.status_code, 400)
        self.assertIn("noindex", response.headers["x-robots-tag"])


if __name__ == "__main__":
    unittest.main()
