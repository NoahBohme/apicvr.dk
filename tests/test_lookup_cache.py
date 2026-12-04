import unittest
from unittest import mock

from apis import searchcvr


class LookupCacheTest(unittest.TestCase):
    def setUp(self):
        searchcvr.search_cvr_api.cache_clear()

    def _hit(self, cvr):
        return {"hits": {"hits": [{"_source": {"Vrvirksomhed": {"cvrNummer": cvr}}}]}}

    def test_success_and_not_found_are_cached_errors_are_not(self):
        responses = {
            1: self._hit(1),
            2: {"hits": {"hits": []}},
            3: {"error": "TRANSPORT_ERROR", "status": None, "message": "boom"},
        }
        calls = []

        def fake_post(query, **kwargs):
            if "terms" in query:
                return {"hits": {"hits": []}}
            cvr = query["term"]["Vrvirksomhed.cvrNummer"]
            calls.append(cvr)
            return responses[cvr]

        with mock.patch.object(searchcvr, "_post_search", side_effect=fake_post):
            for _ in range(3):
                first = searchcvr.search_cvr_api(1)
                self.assertEqual(searchcvr.search_cvr_api(2)["error"], "NOT_FOUND")
                self.assertEqual(searchcvr.search_cvr_api(3)["error"], "TRANSPORT_ERROR")
            first["name"] = "mutated"
            self.assertNotEqual(searchcvr.search_cvr_api(1).get("name"), "mutated")
        self.assertEqual(calls.count(1), 1)
        self.assertEqual(calls.count(2), 1)
        self.assertEqual(calls.count(3), 3)


if __name__ == "__main__":
    unittest.main()
