import unittest
from unittest import mock

import requests

from Option_chain import nse_equity_derivatives_volume as nse

GOOD = {"data": [{"optionType": "Call", "noOfTrades": 10}, {"optionType": "Put", "noOfTrades": 4}],
        "timestamp": "t", "marketStatus": {}}


class Reply:
    def __init__(self, code=200, body=None):
        self.status_code, self.body = code, body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Client Error: Forbidden")

    def json(self):
        return self.body


class FakeSession:
    """403 on the .com API, fine on .in; counts the page visits."""
    def __init__(self, blocked_hosts):
        self.headers, self.blocked, self.calls = {}, blocked_hosts, []

    def get(self, url, **kwargs):
        self.calls.append(url)
        if "/api/" in url:
            return Reply(403) if any(url.startswith(h) for h in self.blocked) else Reply(200, GOOD)
        return Reply(200)


class NseFetchTests(unittest.TestCase):
    def setUp(self):
        nse._session = nse._session_host = None

    def test_visits_the_page_first_then_reads_the_api(self):
        fake = FakeSession(blocked_hosts=[])
        with mock.patch.object(nse.requests, "Session", return_value=fake):
            totals, rows, *_ = nse.fetch_market_data()
        self.assertEqual((totals, rows), ({"Call": 10, "Put": 4}, {"Call": 1, "Put": 1}))
        self.assertTrue(fake.calls[0].endswith("nseindia.com/") and "/api/" in fake.calls[-1])

    def test_other_host_is_tried_when_the_first_says_403(self):
        sessions = iter([FakeSession([nse.HOSTS[0]]), FakeSession([nse.HOSTS[0]])])
        with mock.patch.object(nse.requests, "Session", side_effect=lambda: next(sessions)):
            totals, *_ = nse.fetch_market_data()
        self.assertEqual(totals["Call"], 10)
        self.assertEqual(nse._session_host, nse.HOSTS[1])

    def test_everything_blocked_gives_a_readable_error(self):
        with mock.patch.object(nse.requests, "Session", side_effect=lambda: FakeSession(list(nse.HOSTS))):
            with self.assertRaises(RuntimeError) as caught:
                nse.fetch_market_data()
        self.assertIn("403", str(caught.exception))
        self.assertIsNone(nse._session)


if __name__ == "__main__":
    unittest.main()
