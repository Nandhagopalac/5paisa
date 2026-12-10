"""Made-up prices for --feed demo, shaped like 5paisa's market feed, so the real code paths run (rows, panel, tables)
outside market hours. Not used with real feeds."""
import math
import random
import time

SPOT_CODE = 999920000


class FakeClient:
    def __init__(self, contracts=None):
        self.contracts = contracts
        self.table = {}
        if contracts is not None:
            for row in contracts.itertuples():
                self.table[int(row.ScripCode)] = (float(row.Strike), row.Type if hasattr(row, "Type") else None)
        self.spot = 25700.0
        self.seed = random.Random(7)

    def _spot_now(self):
        t = time.time()
        return self.spot + 35 * math.sin(t / 40) + 8 * math.sin(t / 5)

    def _tick(self, request):
        code = int(request["ScripCode"])
        spot = self._spot_now()
        if code == SPOT_CODE:
            return {"Token": code, "LastRate": spot, "PClose": self.spot - 20, "OpenRate": self.spot - 15,
                    "High": spot + 30, "Low": spot - 40}
        if request.get("ExchType") == "C":
            rng = random.Random(code)
            prev = rng.uniform(300, 3000)
            drift = math.sin(time.time() / 30 + code % 7) * 0.012
            return {"Token": code, "LastRate": prev * (1 + drift), "PClose": prev}
        strike, kind = self.table.get(code, (round(spot / 50) * 50, "CE"))
        wiggle = 1 + 0.01 * math.sin(time.time() / 3 + code % 11)
        time_value = 130 * math.exp(-abs(spot - strike) / 220) * wiggle
        intrinsic = max(spot - strike, 0) if kind == "CE" else max(strike - spot, 0)
        price = round(intrinsic + time_value, 2)
        return {"Token": code, "LastRate": price, "PClose": round(price * 0.96, 2), "High": round(price * 1.12, 2), "OpenInterest": None}

    def fetch_market_feed_scrip(self, requests):
        return {"Data": [self._tick(r) for r in requests]}

    def historical_data(self, *args, **kwargs):
        raise RuntimeError("demo: no candles")

    def get_expiry(self, *args, **kwargs):
        return {}

    def get_option_chain(self, *args, **kwargs):
        return {}
