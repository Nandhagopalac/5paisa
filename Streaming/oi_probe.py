"""Does the 5paisa WebSocket send open interest (OI) tick by tick for an OPTION? Run it for a couple of minutes in market hours:

    python -m Streaming.oi_probe --strike 25400 --side CE --seconds 120

It subscribes the same option on MarketFeedV3 (price, volume) and GetScripInfoForFuture (the only method the docs list for OI),
prints every message with the time it arrived, and ends with how many OI / volume updates came and how far apart they were.
Close the NiceGUI dashboard first: a second WebSocket on the same login can hit 5paisa's connection limit.
Read-only: it never places an order."""
import argparse
import configparser
import json
import threading
import time
from pathlib import Path

from Option_chain import synthetic_future as core

ROOT = Path(__file__).resolve().parents[1]
URL = "wss://openfeed.5paisa.com/feeds/api/chat?Value1={token}|{client}"
OI_KEYS = ("OpenInterest", "OI", "OpenInt", "Oi")


def subscribe_messages(client_code, scrip_code):
    item = [{"Exch": "N", "ExchType": "D", "ScripCode": int(scrip_code)}]
    return [json.dumps({"Method": method, "Operation": "Subscribe", "ClientCode": client_code, "MarketFeedData": item})
            for method in ("MarketFeedV3", "GetScripInfoForFuture")]


def summarize(events):
    """events = [(seconds, 'oi'|'volume', value)] -> a small text report of the update rate of each."""
    lines = []
    for kind in ("oi", "volume"):
        series = [(t, v) for t, k, v in events if k == kind]
        changes = [t for i, (t, v) in enumerate(series) if i == 0 or v != series[i - 1][1]]
        gaps = [b - a for a, b in zip(changes, changes[1:])]
        text = f"{kind.upper():6} {len(series)} messages, {len(changes)} different values"
        if gaps:
            text += f", gap between changes: min {min(gaps):.1f}s · median {sorted(gaps)[len(gaps) // 2]:.1f}s · max {max(gaps):.1f}s"
        lines.append(text if series else f"{kind.upper():6} none received")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--strike", type=float, required=True)
    parser.add_argument("--side", choices=("CE", "PE"), required=True)
    parser.add_argument("--seconds", type=int, default=120)
    args = parser.parse_args()
    import websocket   # websocket-client, installed with py5paisa
    contracts = core.load_contracts()
    expiry = core.upcoming_expiries(contracts, limit=1)[0]
    codes = core.option_codes(contracts, expiry, args.strike)
    if codes is None:
        raise SystemExit(f"no {args.strike:g} contract for {expiry}")
    code = codes[0 if args.side == "CE" else 1]
    parser_ = configparser.ConfigParser(interpolation=None)
    parser_.read(ROOT / "config.ini")
    login = parser_["5paise_login"]
    token, client_code = login["access_token"].strip(), login["CLIENT_CODE"].strip()
    print(f"NIFTY {args.strike:g} {args.side} {expiry} (scrip {code}) for {args.seconds} s ...")
    started, events, stop = time.monotonic(), [], threading.Event()

    def on_open(ws):
        for message in subscribe_messages(client_code, code):
            ws.send(message)

    def on_message(ws, text):
        now = time.monotonic() - started
        try:
            data = json.loads(text)
        except ValueError:
            return
        for item in data if isinstance(data, list) else [data]:
            if not isinstance(item, dict):
                continue
            oi = next((item[k] for k in OI_KEYS if item.get(k) not in (None, "")), None)
            if oi is not None:
                events.append((now, "oi", oi))
            if item.get("TotalQty") not in (None, ""):
                events.append((now, "volume", item["TotalQty"]))
            print(f"{now:7.2f}s  {json.dumps(item)[:200]}")
        if now > args.seconds:
            stop.set()
            ws.close()

    app = websocket.WebSocketApp(URL.format(token=token, client=client_code), on_open=on_open, on_message=on_message,
                                 on_error=lambda w, e: print("error:", e))
    threading.Timer(args.seconds + 5, lambda: app.close()).start()
    app.run_forever()
    print("\n" + summarize(events))


if __name__ == "__main__":
    main()
