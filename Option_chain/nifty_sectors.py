"""Sector + weight ordering for the Live tab's NIFTY 50 table (display order only).

Sector names come from nifty50_sectors.csv (columns: Symbol, Industry). Replace that file to change them.
"""
from pathlib import Path

import pandas as pd

SECTORS_PATH = Path(__file__).resolve().parents[1] / "nifty50_sectors.csv"
OTHER = "Other"
# The dashboard still calls Tata Motors by its old symbol; the sector file uses the new one (same 5paisa code).
ALIASES = {"TMPV": "TATAMOTORS"}
SHORT_NAMES = {"Automobile and Auto Components": "Automobile & Auto",
               "Fast Moving Consumer Goods": "FMCG",
               "Oil Gas & Consumable Fuels": "Oil, Gas & Fuels"}


def load_sectors(path=None):
    """{symbol: sector} for the stocks in the file ({} if it cannot be read)."""
    sectors = {}
    try:
        frame = pd.read_csv(path or SECTORS_PATH).dropna(subset=["Symbol", "Industry"])
        sectors.update(zip(frame["Symbol"].str.strip(), frame["Industry"].str.strip()))
    except (OSError, KeyError, ValueError, AttributeError):
        pass
    for new, old in ALIASES.items():
        if new in sectors:
            sectors[old] = sectors[new]
    return sectors


# Sector line shade by the change shown on it (percent, either direction):
# below FLAT = neutral, below LIGHT = light, below MEDIUM = medium, above that = dark.
SHADE_LIMITS = (0.10, 0.50, 1.00)


def shade(pct):
    """CSS class for a sector line: flat, up1..up3 (green) or dn1..dn3 (red); 3 = strongest."""
    if pct is None:
        return "flat"
    shown = round(pct, 2)                 # decide from the number the person sees
    size = abs(shown)
    if size < SHADE_LIMITS[0]:
        return "flat"
    level = 1 if size < SHADE_LIMITS[1] else 2 if size < SHADE_LIMITS[2] else 3
    return ("up" if shown > 0 else "dn") + str(level)


def listed_rows(rows, sectors):
    """Only the stocks named in the sector file. If the file is unusable, every stock is kept."""
    return [r for r in rows if r["sym"] in sectors] if sectors else list(rows)


def group_by_sector(rows, sectors):
    """Biggest sector (total weight) first; inside a sector, biggest stock first. "Other" is last.

    rows: dicts with sym, wt, pct, imp. The list passed in is not changed.
    Returns dicts: name, rows, wt, imp, pct (weight-averaged change, None without weights).
    """
    found = {}
    for row in rows:
        found.setdefault(sectors.get(row["sym"], OTHER), []).append(row)
    groups = []
    for name, members in found.items():
        members = sorted(members, key=lambda r: (r["wt"] is None, -(r["wt"] or 0), r["sym"]))
        weight = sum(r["wt"] or 0 for r in members)
        impact = sum(r["imp"] or 0 for r in members)
        groups.append({"name": name, "rows": members, "wt": weight, "imp": impact,
                       "pct": impact / weight * 100 if weight else None})
    groups.sort(key=lambda g: (g["name"] == OTHER, -round(g["wt"], 6), g["name"]))
    return groups


def split_columns(groups, columns):
    """Split into at most `columns` lists, keeping the order and whole sectors, as evenly as possible."""
    if not groups:
        return []
    sizes = [1 + len(g["rows"]) for g in groups]       # heading line + stocks

    def pack(limit):
        out, used = [[]], 0
        for group, size in zip(groups, sizes):
            if out[-1] and used + size > limit:
                out.append([])
                used = 0
            out[-1].append(group)
            used += size
        return out

    limit = max(sizes)
    while len(pack(limit)) > columns:
        limit += 1
    return pack(limit)
