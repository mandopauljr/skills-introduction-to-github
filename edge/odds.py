"""Odds watcher (uses The Odds API, https://the-odds-api.com).

Finds three kinds of edge:
  1. VALUE  - a book's price is better than the market's fair (no-vig) price.
  2. MOVES  - the line moved a lot since we first saw it (injury/sharp money).
  3. SHOP   - the best available price per side, so you never take a worse number.
"""
from __future__ import annotations

import os
from collections import defaultdict
from datetime import datetime, timedelta
from statistics import mean, median

from .common import enabled_leagues, get, log, now_utc, open_db

API = "https://api.the-odds-api.com/v4/sports/{key}/odds"


# ---------- odds math ----------
def american_to_decimal(price: float) -> float:
    return 1 + (price / 100 if price > 0 else 100 / -price)


def implied_prob(price: float) -> float:
    return 1 / american_to_decimal(price)


def fmt_price(price: float) -> str:
    return f"+{int(price)}" if price > 0 else str(int(price))


def fmt_point(market: str, point) -> str:
    if point is None:
        return ""
    return f" {point:+g}" if market == "spreads" else f" {point:g}"


# ---------- fetch / store ----------
def fetch(cfg: dict, api_key: str) -> list[dict]:
    oc = cfg["odds"]
    events = []
    for league, lc in enabled_leagues(cfg).items():
        try:
            resp = get(API.format(key=lc["odds_key"]), params={
                "apiKey": api_key, "regions": oc["regions"],
                "markets": ",".join(oc["markets"]), "oddsFormat": "american"})
            log.info("odds %s ok, credits left: %s", league,
                     resp.headers.get("x-requests-remaining"))
            for ev in resp.json():
                ev["league"] = league
                events.append(ev)
        except Exception as e:
            log.warning("odds %s failed: %s", league, e)
    return events


def store_snapshot(conn, events: list[dict], ts: str) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS odds (ts TEXT, event_id TEXT, book TEXT,
                    market TEXT, outcome TEXT, point REAL, price REAL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS odds_ev ON odds(event_id, market, outcome)")
    rows = [(ts, ev["id"], bk["key"], m["key"], o["name"], o.get("point"), o["price"])
            for ev in events for bk in ev.get("bookmakers", [])
            for m in bk.get("markets", []) for o in m.get("outcomes", [])]
    conn.executemany("INSERT INTO odds VALUES (?,?,?,?,?,?,?)", rows)
    conn.execute("DELETE FROM odds WHERE ts < ?", ((now_utc() - timedelta(days=10)).isoformat(),))
    conn.commit()


# ---------- analysis ----------
def _label(ev: dict) -> str:
    start = datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
    return f"[{ev['league'].upper()}] {ev['away_team']} @ {ev['home_team']} ({start:%a %b %d %H:%MZ})"


def find_value(ev: dict, oc: dict) -> list[dict]:
    """Compare each book's best price to the fair (no-vig) price for the exact same line."""
    # fair[(market, outcome, point)] -> list of de-vigged probs, per book
    fair, sharp_fair = defaultdict(list), defaultdict(list)
    prices = defaultdict(list)  # same key -> [(price, book)]
    for bk in ev.get("bookmakers", []):
        for m in bk.get("markets", []):
            outs = m.get("outcomes", [])
            if len(outs) < 2:
                continue
            total = sum(implied_prob(o["price"]) for o in outs)
            for o in outs:
                key = (m["key"], o["name"], o.get("point"))
                p = implied_prob(o["price"]) / total
                fair[key].append(p)
                if bk["key"] in oc.get("sharp_books", []):
                    sharp_fair[key].append(p)
                prices[key].append((o["price"], bk["title"]))
    found = []
    for key, probs in fair.items():
        if len(probs) < oc["min_books"]:
            continue
        fair_p = mean(sharp_fair[key]) if sharp_fair.get(key) else mean(probs)
        price, book = max(prices[key], key=lambda x: american_to_decimal(x[0]))
        ev_pct = (fair_p * american_to_decimal(price) - 1) * 100
        if ev_pct >= oc["min_ev_percent"]:
            market, name, point = key
            fair_price = (1 / fair_p - 1) * 100 if fair_p < 0.5 else -100 * fair_p / (1 - fair_p)
            found.append({"event": _label(ev), "market": market,
                          "pick": f"{name}{fmt_point(market, point)}",
                          "price": price, "book": book, "fair": fair_price, "ev": ev_pct,
                          "books": len(probs), "sharp": bool(sharp_fair.get(key))})
    return found


def find_moves(conn, ev: dict, oc: dict) -> list[str]:
    """Compare today's median line to the earliest snapshot we have."""
    out = []
    for market, limit in (("spreads", oc["spread_move_points"]), ("totals", oc["total_move_points"])):
        name = ev["home_team"] if market == "spreads" else "Over"
        rows = conn.execute("""SELECT ts, point FROM odds WHERE event_id=? AND market=? AND outcome=?
                               AND point IS NOT NULL ORDER BY ts""", (ev["id"], market, name)).fetchall()
        if not rows:
            continue
        first_ts, last_ts = rows[0]["ts"], rows[-1]["ts"]
        if first_ts == last_ts:
            continue
        open_line = median(r["point"] for r in rows if r["ts"] == first_ts)
        now_line = median(r["point"] for r in rows if r["ts"] == last_ts)
        if abs(now_line - open_line) >= limit:
            what = f"{ev['home_team']} spread" if market == "spreads" else "Total"
            out.append(f"📈 {_label(ev)}\n   {what}: {open_line:g} → {now_line:g} "
                       f"(moved {now_line - open_line:+g})")
    for team in (ev["home_team"], ev["away_team"]):
        rows = conn.execute("""SELECT ts, price FROM odds WHERE event_id=? AND market='h2h'
                               AND outcome=? ORDER BY ts""", (ev["id"], team)).fetchall()
        if not rows or rows[0]["ts"] == rows[-1]["ts"]:
            continue
        p0 = median(implied_prob(r["price"]) for r in rows if r["ts"] == rows[0]["ts"])
        p1 = median(implied_prob(r["price"]) for r in rows if r["ts"] == rows[-1]["ts"])
        if abs(p1 - p0) >= oc["moneyline_move_prob"]:
            out.append(f"📈 {_label(ev)}\n   {team} win chance (market): "
                       f"{p0:.0%} → {p1:.0%}")
    return out


def analyze(conn, events: list[dict], oc: dict) -> tuple[list[str], list[str]]:
    horizon = now_utc() + timedelta(hours=oc["lookahead_hours"])
    value, moves = [], []
    for ev in events:
        start = datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
        if start < now_utc() or start > horizon:
            continue
        value += find_value(ev, oc)
        moves += find_moves(conn, ev, oc)
    value.sort(key=lambda v: -v["ev"])
    value_lines = [
        f"💰 {v['event']}\n   {v['pick']} ({v['market']}) {fmt_price(v['price'])} at {v['book']} · "
        f"fair {fmt_price(v['fair'])} · EV +{v['ev']:.1f}% · {v['books']} books"
        f"{' · vs sharp' if v['sharp'] else ''}"
        for v in value]
    return value_lines, moves


def run(cfg: dict) -> list[str]:
    api_key = os.environ.get("ODDS_API_KEY")
    if not api_key:
        log.warning("ODDS_API_KEY not set - skipping odds")
        return []
    conn = open_db("odds.db")
    events = fetch(cfg, api_key)
    store_snapshot(conn, events, now_utc().isoformat())
    value, moves = analyze(conn, events, cfg["odds"])
    return moves + value
