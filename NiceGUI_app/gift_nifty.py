"""GIFT Nifty (the NIFTY future traded on NSE IX in GIFT City, almost 21 hours a day) for the top right corner of the page.

There is no official free feed, so the price is read from the text of a public web page (Angel One first, Groww as the second
choice). That is slower and less certain than a real feed: the page can show a delayed price, and if the site changes its layout the
reading stops until this file is adjusted - then the box says so and keeps the last good value. Information only: no trader uses it."""
import html
import re
import threading
import time
from datetime import datetime

import requests

SOURCES = [("Angel One", "https://www.angelone.in/indices/gift-nifty"),
           ("Groww", "https://www.groww.in/indices/global-indices/sgx-nifty")]
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
           "Accept-Language": "en-IN,en;q=0.9"}
EVERY_SECONDS = 30.0
TIMEOUT = 8
PRICE = re.compile(r"gift\s*nifty\s*(?:live\s*)?([\d,]{5,}(?:\.\d+)?)\s*([+\-\u2212]?\s*[\d,]+(?:\.\d+)?)\s*\(\s*[+\-\u2212]?\s*[\d.]+\s*%\s*\)", re.I)
STAMP = re.compile(r"(?:price as of|last updated at)\s*([^.\n<]{5,32})", re.I)


def page_text(markup):
    """The visible text of a page: scripts and styles dropped, tags replaced by spaces, one line."""
    markup = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", markup)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<[^>]+>", " ", markup))).strip()


def parse(text):
    """{'price', 'change', 'percent', 'stamp'} from the page text, or None when no believable GIFT Nifty price is in it."""
    for match in PRICE.finditer(text):
        try:
            price = float(match.group(1).replace(",", ""))
            change = float(match.group(2).replace("\u2212", "-").replace(" ", "").replace(",", ""))
        except ValueError:
            continue
        if not 5000 <= price <= 100000 or abs(change) > price * 0.2:
            continue                       # a number from some other part of the page
        stamp = STAMP.search(text, match.end())
        previous = price - change
        return {"price": price, "change": change, "percent": (change / previous * 100) if previous else 0.0,
                "stamp": stamp.group(1).strip() if stamp else ""}
    return None


def fetch(sources=SOURCES, session=requests):
    """Try each source in turn; the first believable answer wins. Returns the reading plus its source name, or None."""
    for name, url in sources:
        try:
            answer = session.get(url, headers=HEADERS, timeout=TIMEOUT)
            if answer.status_code != 200:
                continue
            found = parse(page_text(answer.text))
        except (requests.RequestException, ValueError):
            continue
        if found:
            return {**found, "source": name}
    return None


_lock = threading.Lock()
_state = {"data": None, "at": 0.0, "tried": 0.0, "failed": False}


def refresh(now=None, getter=fetch):
    """Read the page at most once every EVERY_SECONDS, however many browsers are open. A failure keeps the last good value."""
    now = time.time() if now is None else now
    with _lock:
        if now - _state["tried"] < EVERY_SECONDS:
            return dict(_state)
        _state["tried"] = now
    found = getter()
    with _lock:
        if found:
            _state.update(data=found, at=now, failed=False)
        else:
            _state["failed"] = True
        return dict(_state)


def current():
    with _lock:
        return dict(_state)


def badge_html(state, spot=None, now=None):
    """The small box: price, change (green / red), the gap to the NIFTY spot and the time the page quotes."""
    box = ('display:inline-block;text-align:right;line-height:1.25;padding:3px 10px;border-radius:8px;background:#fff;'
           'box-shadow:0 1px 4px rgba(20,33,61,.12);font-size:11px;color:#64748b;')
    data = (state or {}).get("data")
    if not data:
        text = "could not read it (will retry)" if (state or {}).get("failed") else "reading..."
        return f'<div style="{box}"><b style="color:#334155">GIFT NIFTY</b><br>{text}</div>'
    colour = "#16a34a" if data["change"] >= 0 else "#dc2626"
    gap = f" · {data['price'] - float(spot):+,.2f} vs NIFTY spot" if spot else ""
    age = ""
    if state.get("failed"):
        old = int(((time.time() if now is None else now) - state["at"]) // 60)
        age = f' · <span style="color:#b45309">last good {old} min ago</span>'
    stamp = f" · {html.escape(data['stamp'])}" if data.get("stamp") else ""
    return (f'<div style="{box}"><span style="font-weight:700;color:#334155">GIFT NIFTY</span> '
            f'<b style="font-size:17px;color:{colour}">{data["price"]:,.2f}</b> '
            f'<b style="color:{colour}">{data["change"]:+,.2f} ({data["percent"]:+.2f}%)</b><br>'
            f'{html.escape(data["source"])}{stamp}{gap}{age}</div>')
