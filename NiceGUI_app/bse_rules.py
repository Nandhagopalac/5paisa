"""The BSE Sensex entry rules: the settings (kept in data/history/bse_rules.json) and the live check of every rule.

These rules only show what the Sensex says right now (CE or PE, and which rule passes). They send no order."""
import json
from pathlib import Path

PATH = Path(__file__).resolve().parent.parent / "data" / "history" / "bse_rules.json"

DEFAULTS = {
    "use_top_green": True, "top_n": 3,          # 1. top N of TOP 5 NOW all up (CE) or all down (PE)
    "use_top_move": True, "top_move_pct": 0.50,  # 2. and each of them moved more than this % the same way
    "use_sensex_move": True,                     # 3. Sensex move (est.) above 0 = CE, below 0 = PE
    "use_breadth": True, "breadth_up_min": 5,    # 4. advancing stocks > N for CE, <= N for PE
}


def load(path=None):
    cfg = dict(DEFAULTS)
    try:
        saved = json.loads(Path(path or PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    for key, default in DEFAULTS.items():
        if key in saved:
            try:
                cfg[key] = (bool(saved[key]) if isinstance(default, bool)
                            else int(saved[key]) if isinstance(default, int) else float(saved[key]))
            except (TypeError, ValueError):
                pass
    cfg["top_n"] = min(max(int(cfg["top_n"]), 1), 5)
    cfg["top_move_pct"] = max(float(cfg["top_move_pct"]), 0.0)
    cfg["breadth_up_min"] = min(max(int(cfg["breadth_up_min"]), 0), 30)
    return cfg


def save(cfg, path=None):
    path = Path(path or PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({k: cfg[k] for k in DEFAULTS}, indent=1), encoding="utf-8")


def checks_for(side, rows, cfg):
    """[(rule, passed, detail)] for CE or PE. rows = the 30 Sensex stocks, heaviest first (the top 5 are rows[:5])."""
    ce = side == "CE"
    out = []
    top = rows[:cfg["top_n"]]
    names = ", ".join(f"{r['sym']} {r['pct']:+.2f}%" for r in top)
    if cfg["use_top_green"]:
        good = bool(top) and all((r["pct"] > 0) if ce else (r["pct"] < 0) for r in top)
        out.append((f"Top {cfg['top_n']} of TOP 5 NOW {'green' if ce else 'red'}", good, names or "no data"))
    if cfg["use_top_move"]:
        limit = cfg["top_move_pct"]
        good = bool(top) and all((r["pct"] > limit) if ce else (r["pct"] < -limit) for r in top)
        out.append((f"Top {cfg['top_n']} each {'>' if ce else '<'} {'+' if ce else '-'}{limit:.2f}%", good, names or "no data"))
    if cfg["use_sensex_move"]:
        net = sum(r["imp"] for r in rows)
        out.append((f"Sensex move (est.) {'positive' if ce else 'negative'}", net > 0 if ce else net < 0, f"{net:+.3f} pp"))
    if cfg["use_breadth"]:
        up = sum(1 for r in rows if r["pct"] > 0)
        out.append((f"Market breadth: up {'>' if ce else '<='} {cfg['breadth_up_min']}",
                    up > cfg["breadth_up_min"] if ce else up <= cfg["breadth_up_min"], f"up is {up}"))
    return out


def decision(rows, cfg, market_open):
    """The same shape the Live tab uses for its rules line. The side leans the way the Sensex move (est.) points;
    exactly 0 falls back to the top stocks, then to the market breadth."""
    if not rows:
        return None
    net = sum(r["imp"] for r in rows)
    if net:
        side = "CE" if net > 0 else "PE"
    else:
        top = rows[:cfg["top_n"]]
        up = sum(1 for r in rows if r["pct"] > 0)
        side = ("CE" if all(r["pct"] > 0 for r in top) else "PE" if all(r["pct"] < 0 for r in top)
                else "CE" if up > cfg["breadth_up_min"] else "PE")
    return {"side": side, "checks": {s: checks_for(s, rows, cfg) for s in ("CE", "PE")}, "market_open": market_open,
            "top_stocks": cfg["top_n"], "top": [(r["sym"], r["pct"]) for r in rows[:cfg["top_n"]]]}
