import sqlite3
from datetime import timedelta

import pytest

from edge import news, odds
from edge.common import load_config, now_utc

CFG = load_config()


def iso(dt):
    return dt.isoformat().replace("+00:00", "Z")


RSS = f"""<?xml version="1.0"?><rss><channel>
<item><title>Cowboys QB ruled out vs. Eagles with ankle injury</title>
<description>The starter did not practice all week.</description>
<link>https://x.test/1</link><pubDate>{now_utc():%a, %d %b %Y %H:%M:%S +0000}</pubDate></item>
<item><title>Five takeaways from the weekend</title><description>Fun stuff.</description>
<link>https://x.test/2</link><pubDate>{now_utc():%a, %d %b %Y %H:%M:%S +0000}</pubDate></item>
<item><title>Old news: star suspended</title><description></description>
<link>https://x.test/3</link><pubDate>Mon, 01 Jan 2024 00:00:00 +0000</pubDate></item>
</channel></rss>"""


def test_news_scoring_filter_and_dedupe():
    conn = sqlite3.connect(":memory:")
    stories = news.parse_rss(RSS, "nfl", "Test")
    assert len(stories) == 3
    picked = news.select_new(stories, CFG, conn)
    assert [s.title for s in picked] == ["Cowboys QB ruled out vs. Eagles with ankle injury"]
    s = picked[0]
    assert "ruled out" in s.hits and "★Dallas Cowboys" not in s.hits  # "Cowboys" alone isn't full name
    assert s.score >= 6
    # second run: already alerted, nothing new
    assert news.select_new(news.parse_rss(RSS, "nfl", "Test"), CFG, conn) == []


def test_keyword_word_boundaries():
    s = news.score_story(news.Story("nba", "t", "Interest rates and restaurants", "", "", None), CFG)
    assert s.score == 0  # "rest"/"resting" must not match inside other words


def test_espn_parse():
    data = {"articles": [{"headline": "Star placed on IR", "description": "d",
                          "published": "2026-11-18T12:00:00Z",
                          "links": {"web": {"href": "https://espn.test/a"}}}]}
    [s] = news.parse_espn(data, "nfl")
    assert s.url == "https://espn.test/a" and s.published.year == 2026


def test_odds_math():
    assert odds.american_to_decimal(150) == 2.5
    assert odds.american_to_decimal(-200) == pytest.approx(1.5)
    assert odds.implied_prob(-110) == pytest.approx(0.5238, abs=1e-4)


def _event(home_price_at_outlier=150, spread=-3.5):
    books = []
    for i, (h, a) in enumerate([(-150, 130), (-155, 135), (-145, 125), (-150, 130)]):
        books.append({"key": f"b{i}", "title": f"Book{i}", "markets": [
            {"key": "h2h", "outcomes": [{"name": "Home", "price": h}, {"name": "Away", "price": a}]},
            {"key": "spreads", "outcomes": [{"name": "Home", "price": -110, "point": spread},
                                            {"name": "Away", "price": -110, "point": -spread}]}]})
    # one book way out of line on the away moneyline
    books.append({"key": "soft", "title": "SoftBook", "markets": [
        {"key": "h2h", "outcomes": [{"name": "Home", "price": -170},
                                    {"name": "Away", "price": home_price_at_outlier}]}]})
    return {"id": "e1", "league": "nfl", "home_team": "Home", "away_team": "Away",
            "commence_time": iso(now_utc() + timedelta(hours=20)), "bookmakers": books}


def test_value_finder_flags_outlier_price():
    found = odds.find_value(_event(), CFG["odds"])
    assert len(found) == 1
    v = found[0]
    assert v["pick"] == "Away" and v["price"] == 150 and v["book"] == "SoftBook"
    assert 2 < v["ev"] < 15
    # a fair market has no value
    assert odds.find_value(_event(home_price_at_outlier=130), CFG["odds"]) == []


def test_line_move_detection():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    t0, t1 = iso(now_utc() - timedelta(hours=6)), iso(now_utc())
    odds.store_snapshot(conn, [_event(spread=-3.5)], t0)
    odds.store_snapshot(conn, [_event(spread=-6.0)], t1)
    value, moves = odds.analyze(conn, [_event(spread=-6.0)], CFG["odds"])
    assert any("-3.5 → -6" in m for m in moves)


def test_notify_chunks():
    from edge.notify import _chunks
    parts = _chunks(["x" * 1000] * 5, 1900)
    assert len(parts) == 5 and all(len(p) <= 1900 for p in parts)
