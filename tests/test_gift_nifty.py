import unittest

from NiceGUI_app import gift_nifty as g

ANGEL = "<html><script>var a=1;</script><body><h1>Gift Nifty</h1><div>Gift Nifty 25,819.5 +20.0 (0.08%) Price as of 20 Dec 2026 04:15.</div></body></html>"
GROWW = "<div>GIFT NIFTY</div><div>25,820.00</div><div>+30.50 (0.12%) 1D</div><p>Last updated at 19 Dec, 02:44 AM</p>"


class FakeAnswer:
    def __init__(self, text, status=200):
        self.text, self.status_code = text, status


class FakeSession:
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def get(self, url, **kwargs):
        self.asked.append(url)
        answer = self.answers[url]
        if isinstance(answer, Exception):
            raise answer
        return answer


class ParseTests(unittest.TestCase):
    def test_angel_one_text(self):
        found = g.parse(g.page_text(ANGEL))
        self.assertEqual((found["price"], found["change"]), (25819.5, 20.0))
        self.assertEqual(found["stamp"], "20 Dec 2026 04:15")

    def test_groww_text_with_the_parts_in_separate_tags(self):
        found = g.parse(g.page_text(GROWW))
        self.assertEqual((found["price"], found["change"]), (25820.0, 30.5))
        self.assertAlmostEqual(found["percent"], 0.118, places=2)

    def test_a_fall_is_negative_and_unrelated_numbers_are_ignored(self):
        self.assertEqual(g.parse("Gift Nifty 23,999.5 -73.0 (0.30%) Price as of 05 Sept 2026 12:00.")["change"], -73.0)
        self.assertIsNone(g.parse("Gift Nifty 2026 +1 (0.1%)"))
        self.assertIsNone(g.parse("nothing here"))

    def test_second_source_is_used_when_the_first_fails(self):
        urls = [u for _, u in g.SOURCES]
        session = FakeSession({urls[0]: FakeAnswer("", 403), urls[1]: FakeAnswer(GROWW)})
        found = g.fetch(session=session)
        self.assertEqual((found["price"], found["source"]), (25820.0, "Groww"))
        broken = FakeSession({urls[0]: ValueError("x"), urls[1]: FakeAnswer("<p>changed layout</p>")})
        self.assertIsNone(g.fetch(session=broken))


class RefreshAndBadgeTests(unittest.TestCase):
    def setUp(self):
        g._state.update(data=None, at=0.0, tried=0.0, failed=False)

    def test_reads_at_most_once_per_interval_and_keeps_the_last_good_value(self):
        calls = []
        good = {"price": 25800.0, "change": -10.0, "percent": -0.04, "stamp": "x", "source": "Angel One"}
        g.refresh(now=1000.0, getter=lambda: calls.append(1) or good)
        g.refresh(now=1010.0, getter=lambda: calls.append(1) or good)        # too soon: no second read
        self.assertEqual(len(calls), 1)
        state = g.refresh(now=1100.0, getter=lambda: None)                    # the page failed
        self.assertTrue(state["failed"])
        self.assertEqual(state["data"]["price"], 25800.0)

    def test_badge_text(self):
        good = {"price": 25819.5, "change": 20.0, "percent": 0.08, "stamp": "20 Dec 2026 04:15", "source": "Angel One"}
        shown = g.badge_html({"data": good, "at": 0, "failed": False}, spot=25728.55)
        self.assertIn("25,819.50", shown)
        self.assertIn("+90.95 vs NIFTY spot", shown)
        self.assertIn("#16a34a", shown)
        self.assertIn("reading", g.badge_html({"data": None, "failed": False}))
        self.assertIn("could not read", g.badge_html({"data": None, "failed": True}))
        self.assertIn("last good", g.badge_html({"data": good, "at": 0, "failed": True}, now=600))


if __name__ == "__main__":
    unittest.main()
