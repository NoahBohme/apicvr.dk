"""Konkurskarantæne register: sync, deletion, staleness, API and noindex.

All data here is invented. Run with: python -m unittest discover tests
"""
import datetime as dt
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

_tmp = tempfile.TemporaryDirectory()
os.environ.setdefault("STATS_DB_PATH", os.path.join(_tmp.name, "stats.db"))
os.environ["OAK_DB_PATH"] = os.path.join(_tmp.name, "oak.db")
os.environ["OAK_SYNC"] = "0"

import anyio  # noqa: E402
import anyio.from_thread  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

# Starlette 0.19's test client predates anyio 4, which moved this function.
if not hasattr(anyio, "start_blocking_portal"):
    anyio.start_blocking_portal = anyio.from_thread.start_blocking_portal

from app.main import app  # noqa: E402
from app.modules import konkurskarantaene as register  # noqa: E402

async def served_app(scope, receive, send):
    # The test client advertises a template-debug extension that, in Starlette
    # 0.19, breaks BaseHTTPMiddleware. uvicorn does not, so drop it here too.
    scope.pop("extensions", None)
    await app(scope, receive, send)


FUTURE = (register.today() + dt.timedelta(days=700)).isoformat()
TODAY = register.today().isoformat()
PAST = (register.today() - dt.timedelta(days=1)).isoformat()


def doc(number, name, almindelig=FUTURE, skaerpet=None, entity=None):
    return {
        "enhedsNummer": number,
        "entitetsId": entity or f"entity-{number}",
        "navne": name,
        "opdateret": "2026-01-01T00:00:00.000Z",
        "konkurskarantaeneOphoer": almindelig,
        "skaerpetKonkurskarantaeneOphoer": skaerpet,
        # Must never be stored or shown, even if upstream sends it.
        "adresse": {"vejnavn": "Hemmelighedsvej"},
    }


ANNA = doc(4000000001, "Anna Testesen")
BO = doc(4000000002, "Bo Prøve-Hansen", almindelig=None, skaerpet=FUTURE)
NO_NUMBER = doc(None, "Carl Uden Nummer", entity="abc-123")


class FakeResponse:
    def __init__(self, body, status=200):
        self.status_code = status
        self._body = body

    def json(self):
        return self._body


class FakeOAK:
    """Scroll API that serves `docs` two at a time."""

    def __init__(self, docs, total=None, fail_after=None):
        self.docs, self.fail_after = docs, fail_after
        self.total = len(docs) if total is None else total
        self.position, self.calls = 0, []

    def request(self, method, url, json=None, **kwargs):
        self.calls.append((method, url, json))
        if method == "DELETE":
            return FakeResponse({})
        if self.fail_after is not None and len(self.calls) > self.fail_after:
            return FakeResponse({}, status=500)
        page = self.docs[self.position:self.position + 2]
        self.position += 2
        return FakeResponse({
            "_scroll_id": "s1",
            "timed_out": False,
            "_shards": {"failed": 0},
            "hits": {"total": self.total, "hits": [{"_source": d} for d in page]},
        })


def role(cvr, firm, kind="direktion", since="2019-01-01", until=None):
    """One company relation as the participant index returns it."""
    hovedtype, name, attribute, value = {
        "direktion": ("LEDELSESORGAN", "Direktion", "FUNKTION", "DIREKTØR"),
        "ejer": ("REGISTER", "EJERREGISTER", "EJERANDEL_PROCENT", "0.5"),
        "stifter": ("STIFTERE", "Stiftere", "FUNKTION", "STIFTERE"),
    }[kind]
    period = {"gyldigFra": since, "gyldigTil": until}
    return {
        "virksomhed": {"cvrNummer": cvr, "navne": [{"navn": firm, "periode": {"gyldigFra": since}}]},
        "organisationer": [{
            "hovedtype": hovedtype,
            "organisationsNavn": [{"navn": name}],
            "medlemsData": [{"attributter": [{"type": attribute, "vaerdier": [
                {"vaerdi": value, "periode": period}]}]}],
        }],
    }


class FakeParticipants:
    def __init__(self, roles=None, status=200):
        self.roles, self.status = roles or {}, status

    def request(self, method, url, json=None, **kwargs):
        numbers = json["query"]["terms"]["Vrdeltagerperson.enhedsNummer"]
        hits = [{"_source": {"Vrdeltagerperson": {
            "enhedsNummer": n, "virksomhedSummariskRelation": self.roles[n]}}}
            for n in numbers if n in self.roles]
        return FakeResponse({"hits": {"hits": hits}}, status=self.status)


ROLES = {
    4000000001: [role(11111111, "Eksempel ApS", until="2024-05-01"),
                 role(11111111, "Eksempel ApS", "ejer"),
                 role(22222222, "Kun Stiftet ApS", "stifter")],
    4000000002: [role(11111111, "Eksempel ApS", until="2020-01-01")],
}


class RegisterTestCase(unittest.TestCase):
    def setUp(self):
        for path in (register.db_path(), register.db_path() + ".lock"):
            if os.path.exists(path):
                os.remove(path)
        register._cache.update(register._EMPTY, stamp=None)
        patches = [
            mock.patch.object(register, "_PAGE_PAUSE", 0),
            mock.patch.dict(os.environ, {"KONKURSKARANTAENE_INDEXING": "", "KONKURSKARANTAENE_SKJUL": ""}),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.client = TestClient(served_app)

    def sync(self, *docs, **kwargs):
        return register.sync(FakeOAK(list(docs), **kwargs))

    def age_copy(self, hours):
        then = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)).isoformat()
        conn = sqlite3.connect(register.db_path())
        with conn:
            conn.execute("UPDATE meta SET v = ? WHERE k != 'last_error'", (then,))
        conn.close()
        register._cache.update(stamp=None)

    def names(self):
        return [r["navn"] for r in register.snapshot()[0]]


class SyncTest(RegisterTestCase):
    def test_fetches_every_page_and_clears_the_scroll(self):
        oak = FakeOAK([ANNA, BO, NO_NUMBER])
        self.assertEqual(register.sync(oak), 3)
        self.assertEqual(self.names(), ["Anna Testesen", "Bo Prøve-Hansen", "Carl Uden Nummer"])
        self.assertEqual(oak.calls[-1][0], "DELETE")
        self.assertNotIn("adresse", oak.calls[0][2]["_source"])
        with open(register.db_path(), "rb") as f:
            self.assertNotIn(b"Hemmelighedsvej", f.read())

    def test_record_without_enhedsnummer_gets_its_own_key(self):
        self.sync(NO_NUMBER)
        record = register.snapshot()[0][0]
        self.assertEqual(record["id"], "e-abc-123")
        self.assertIsNone(record["enhedsnummer"])

    def test_removed_and_expired_records_are_deleted(self):
        self.sync(ANNA, BO, NO_NUMBER)
        expired = doc(4000000003, "Dorte Udløbet", almindelig=PAST)
        self.sync(ANNA, expired)  # Bo and Carl removed upstream
        self.assertEqual(self.names(), ["Anna Testesen"])
        with open(register.db_path(), "rb") as f:
            raw = f.read()
        for gone in ("Bo Prøve", "Carl Uden", "Dorte"):
            self.assertNotIn(gone.encode(), raw, "deleted data left on disk")

    def test_expiry_applies_between_syncs(self):
        self.sync(ANNA, doc(4000000004, "Erik Idag", almindelig=TODAY))
        self.assertIn("Erik Idag", self.names())  # still active on the last day
        tomorrow = register.today() + dt.timedelta(days=1)
        with mock.patch.object(register, "today", return_value=tomorrow):
            self.assertEqual(self.names(), ["Anna Testesen"])

    def test_incomplete_or_suspicious_responses_change_nothing(self):
        self.sync(ANNA, BO)
        for oak in (
            FakeOAK([ANNA], total=2),
            FakeOAK([ANNA, BO, NO_NUMBER], fail_after=1),
            FakeOAK([]),
            FakeOAK([doc(1, "Forkert Dato", almindelig="31/12/2030")]),
        ):
            with self.assertRaises(register.SyncError):
                register.sync(oak)
            self.assertEqual(self.names(), ["Anna Testesen", "Bo Prøve-Hansen"])

    def test_halved_register_is_rejected(self):
        many = [doc(4000001000 + i, f"Person Nummer{i}") for i in range(150)]
        self.sync(*many)
        with self.assertRaises(register.SyncError):
            self.sync(*many[:10])
        self.assertEqual(len(register.snapshot()[0]), 150)

    def test_due_logic_backs_off(self):
        with mock.patch.object(register, "sync") as sync, mock.patch.object(register, "sync_relations"):
            self.assertTrue(register.sync_if_due())
            sync.assert_called_once()
        self.sync(ANNA)
        register.sync_relations(FakeParticipants())
        self.assertFalse(register.sync_if_due())
        self.age_copy(24)
        with mock.patch.object(register, "sync"), mock.patch.object(register, "sync_relations") as roles:
            self.assertTrue(register.sync_if_due())
            roles.assert_called_once()

    def test_only_a_failure_delays_the_next_attempt(self):
        self.sync(ANNA)  # roles never synced, e.g. right after a deploy
        with mock.patch.object(register, "sync"), mock.patch.object(register, "sync_relations"):
            self.assertTrue(register.sync_if_due())
        with self.assertRaises(register.SyncError):
            register.sync_relations(FakeParticipants(status=500))
        self.assertFalse(register.sync_if_due())

    def test_suppressed_record_is_hidden_at_once(self):
        self.sync(ANNA, BO)
        os.environ["KONKURSKARANTAENE_SKJUL"] = "4000000001"
        self.assertEqual(self.names(), ["Bo Prøve-Hansen"])
        self.assertEqual(self.client.get("/konkurskarantaene/person/4000000001").status_code, 410)


class StaleTest(RegisterTestCase):
    def test_nothing_personal_is_served_after_48_hours(self):
        self.sync(ANNA)
        self.age_copy(47)
        self.assertEqual(self.client.get("/konkurskarantaene/person/4000000001").status_code, 200)
        self.age_copy(49)
        os.environ["KONKURSKARANTAENE_INDEXING"] = "true"
        for url in (
            "/konkurskarantaene/person/4000000001",
            "/konkurskarantaene/register",
            "/konkurskarantaene/oversigt",
            "/api/v1/konkurskarantaene",
            "/api/v1/konkurskarantaene/search?navn=anna",
            "/api/v1/konkurskarantaene/4000000001",
        ):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 503, url)
            self.assertNotIn("Testesen", response.text, url)
        self.assertNotIn("/person/", self.client.get("/sitemap.xml").text)
        self.assertEqual(self.client.get("/konkurskarantaene").status_code, 200)

    def test_never_synced(self):
        self.assertEqual(self.client.get("/api/v1/konkurskarantaene").status_code, 503)


class ApiTest(RegisterTestCase):
    def setUp(self):
        super().setUp()
        self.sync(ANNA, BO, NO_NUMBER)

    def test_list_pages_and_headers(self):
        response = self.client.get("/api/v1/konkurskarantaene?limit=1&offset=1")
        body = response.json()
        self.assertEqual(body["antal"], 3)
        self.assertEqual([r["navn"] for r in body["resultater"]], ["Bo Prøve-Hansen"])
        self.assertEqual(body["resultater"][0]["type"], "skaerpet")
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.headers["x-robots-tag"], "noindex")
        self.assertNotIn("Hemmelighedsvej", response.text)
        self.assertEqual(self.client.get("/api/v1/konkurskarantaene?limit=501").status_code, 422)

    def test_search(self):
        def hits(q):
            return [r["navn"] for r in self.client.get(
                "/api/v1/konkurskarantaene/search", params={"navn": q}).json()["resultater"]]

        self.assertEqual(hits("hansen bo"), ["Bo Prøve-Hansen"])
        self.assertEqual(hits("ANN"), ["Anna Testesen"])
        self.assertEqual(hits("nna"), [])
        self.assertEqual(hits("--"), [])
        self.assertEqual(self.client.get("/api/v1/konkurskarantaene/search?navn=a").status_code, 422)

    def test_lookup_and_410_after_removal(self):
        response = self.client.get("/api/v1/konkurskarantaene/4000000001")
        self.assertEqual(response.json()["udloeber"], FUTURE)
        self.sync(BO, NO_NUMBER)
        gone = self.client.get("/api/v1/konkurskarantaene/4000000001")
        self.assertEqual(gone.status_code, 410)
        self.assertEqual(gone.json()["detail"]["error"], "GONE")
        page = self.client.get("/konkurskarantaene/person/4000000001")
        self.assertEqual(page.status_code, 410)
        self.assertNotIn("Testesen", page.text)

    def test_company_routes_still_work(self):
        with mock.patch("app.main.search_cvr_api", return_value={"error": "NOT_FOUND"}) as lookup:
            self.assertEqual(self.client.get("/api/v1/12345678").status_code, 404)
            lookup.assert_called_once_with(12345678)

    def test_documented(self):
        paths = self.client.get("/openapi.json").json()["paths"]
        for path in ("/api/v1/konkurskarantaene", "/api/v1/konkurskarantaene/search",
                     "/api/v1/konkurskarantaene/{enhedsnummer}"):
            self.assertIn(path, paths)
        for url in ("/api-dokumentation/", "/en/api-reference/", "/llms.txt"):
            self.assertIn("/api/v1/konkurskarantaene", self.client.get(url).text, url)


class CompanyLinkTest(RegisterTestCase):
    def setUp(self):
        super().setUp()
        self.sync(ANNA, BO)
        register.sync_relations(FakeParticipants(ROLES))

    def lookup(self, cvr=11111111):
        company = {"vat": cvr, "name": "Eksempel ApS"}
        with mock.patch("app.main.search_cvr_api", return_value=company):
            return self.client.get(f"/api/v1/{cvr}").json()["konkurskarantaene"]

    def test_current_and_former_roles(self):
        anna, bo = register.company_matches(11111111)
        self.assertTrue(anna["aktuel"])
        self.assertEqual([(r["rolle"], r["aktuel"]) for r in anna["roller"]],
                         [("Legal ejer", True), ("Direktør", False)])
        self.assertFalse(bo["aktuel"])
        self.assertEqual(register.company_matches(22222222), [])  # founders don't count

    def test_endpoint_and_tag(self):
        body = self.client.get("/api/v1/11111111/konkurskarantaene").json()
        self.assertEqual([p["navn"] for p in body["personer"]], ["Anna Testesen", "Bo Prøve-Hansen"])
        self.assertEqual([m["enhedsnummer"] for m in self.lookup()], [4000000001, 4000000002])
        self.assertEqual(self.lookup(33333333), [])

    def test_search_results_are_tagged(self):
        with mock.patch("app.main.search_cvr_by_name", return_value=[{"vat": 11111111}, {"vat": 5}]):
            first, second = self.client.get("/api/v1/search/company/x").json()
        self.assertEqual(len(first["konkurskarantaene"]), 2)
        self.assertEqual(second["konkurskarantaene"], [])

    def test_unchecked_is_null_not_clean(self):
        self.age_copy(49)
        self.assertIsNone(self.lookup())
        self.assertEqual(self.client.get("/api/v1/11111111/konkurskarantaene").status_code, 503)
        self.assertEqual(self.client.get("/konkurskarantaene/virksomhed/11111111").status_code, 503)

    def test_removed_person_takes_the_company_links_along(self):
        self.sync(BO)
        self.assertEqual([m["navn"] for m in register.company_matches(11111111)], ["Bo Prøve-Hansen"])
        self.sync(doc(4000000009, "Ny Person"))
        self.assertEqual(self.client.get("/konkurskarantaene/virksomhed/11111111").status_code, 410)
        with open(register.db_path(), "rb") as f:
            self.assertNotIn(b"Eksempel ApS", f.read())

    def test_failed_role_sync_keeps_the_old_links(self):
        with self.assertRaises(register.SyncError):
            register.sync_relations(FakeParticipants(status=500))
        self.assertEqual(len(register.company_matches(11111111)), 2)

    def test_pages_link_both_ways(self):
        person = self.client.get("/konkurskarantaene/person/4000000001").text
        self.assertIn("/konkurskarantaene/virksomhed/11111111", person)
        company = self.client.get("/konkurskarantaene/virksomhed/11111111")
        self.assertEqual(company.status_code, 200)
        self.assertIn("/konkurskarantaene/person/4000000002", company.text)
        self.assertIn("noindex", company.headers["x-robots-tag"])

    def test_company_page_shows_the_notice(self):
        info = {"vat": 11111111, "name": "Eksempel ApS", "p_units": [], "direktion": [],
                "fuldt_ansvarlige": [], "ejere": []}
        for url in ("/da/virksomhed/11111111", "/en/company/11111111"):
            with mock.patch("app.main.search_cvr_api", return_value=dict(info)):
                self.assertIn("/konkurskarantaene/virksomhed/11111111", self.client.get(url).text, url)

    def test_company_sitemap_follows_the_flag(self):
        url = "/sitemap-konkurskarantaene-virksomheder-1.xml"
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertNotIn(url, self.client.get("/robots.txt").text)
        os.environ["KONKURSKARANTAENE_INDEXING"] = "true"
        self.assertIn(url, self.client.get("/robots.txt").text)
        self.assertIn("/konkurskarantaene/virksomhed/11111111<", self.client.get(url).text)
        self.assertNotIn("22222222", self.client.get(url).text)
        page = self.client.get("/konkurskarantaene/virksomhed/11111111")
        self.assertIn('content="index, follow', page.text)


class IndexingFlagTest(RegisterTestCase):
    NAME_PAGES = ("/konkurskarantaene/register", "/konkurskarantaene/person/4000000001")
    OPEN_PAGES = ("/konkurskarantaene", "/konkurskarantaene/oversigt",
                  "/konkurskarantaene/api", "/konkurskarantaene/indsigelse")

    def setUp(self):
        super().setUp()
        self.sync(ANNA, BO)

    def test_default_is_noindex_and_not_in_sitemap(self):
        for url in self.NAME_PAGES:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            self.assertIn('<meta name="robots" content="noindex, nofollow">', response.text)
            self.assertEqual(response.headers["x-robots-tag"], "noindex, nofollow")
            self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertNotIn('rel="canonical"', response.text)
            self.assertNotIn("Hemmelighedsvej", response.text)
        sitemap = self.client.get("/sitemap.xml").text
        self.assertNotIn("/person/", sitemap)
        self.assertNotIn("/konkurskarantaene/register", sitemap)
        for url in self.OPEN_PAGES:
            self.assertIn(f"<loc>https://apicvr.dk{url}</loc>", sitemap)

    def test_pages_without_names_are_indexable(self):
        for url in self.OPEN_PAGES:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            self.assertIn('content="index, follow', response.text, url)
            self.assertNotIn("Testesen", response.text, url)

    def test_flag_turns_indexing_on(self):
        os.environ["KONKURSKARANTAENE_INDEXING"] = "true"
        for url in self.NAME_PAGES:
            response = self.client.get(url)
            self.assertIn('content="index, follow', response.text, url)
            self.assertNotIn("x-robots-tag", response.headers)
        sitemap = self.client.get("/sitemap.xml").text
        self.assertIn("/konkurskarantaene/person/4000000001<", sitemap)
        self.assertIn("/konkurskarantaene/register<", sitemap)
        # Search results and gone pages stay out regardless.
        for url in ("/konkurskarantaene/register?q=anna", "/konkurskarantaene/person/999"):
            self.assertIn("noindex", self.client.get(url).headers["x-robots-tag"], url)
        self.sync(BO)
        self.assertNotIn("/person/4000000001<", self.client.get("/sitemap.xml").text)

    def test_names_are_escaped(self):
        self.sync(doc(4000000009, "<script>alert(1)</script>"))
        for url in ("/konkurskarantaene/register", "/konkurskarantaene/person/4000000009"):
            self.assertNotIn("<script>alert", self.client.get(url).text, url)


if __name__ == "__main__":
    unittest.main()
