"""News + injury scanner.

Pulls headlines from ESPN's news API and RSS wires, scores each one for
betting relevance (injuries, lineup changes, suspensions, weather...),
and returns only new, high-scoring stories.
"""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from .common import enabled_leagues, get, log, now_utc, open_db


@dataclass
class Story:
    league: str
    source: str
    title: str
    summary: str
    url: str
    published: datetime | None
    score: int = 0
    hits: list[str] = field(default_factory=list)

    @property
    def uid(self) -> str:
        # Same headline from two feeds counts once.
        key = re.sub(r"\W+", "", self.title.lower())
        return hashlib.sha1(key.encode()).hexdigest()


def _parse_date(text: str | None) -> datetime | None:
    if not text:
        return None
    text = text.strip()
    try:
        dt = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _strip_html(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or "")).strip()


def parse_rss(xml_text: str, league: str, source: str) -> list[Story]:
    """Parse RSS 2.0 or Atom into stories."""
    root = ET.fromstring(xml_text)
    out = []
    atom = "{http://www.w3.org/2005/Atom}"
    for item in root.iter("item"):
        out.append(Story(
            league, source,
            _strip_html(item.findtext("title", "")),
            _strip_html(item.findtext("description", "")),
            (item.findtext("link") or "").strip(),
            _parse_date(item.findtext("pubDate")),
        ))
    for entry in root.iter(f"{atom}entry"):
        link = entry.find(f"{atom}link")
        out.append(Story(
            league, source,
            _strip_html(entry.findtext(f"{atom}title", "")),
            _strip_html(entry.findtext(f"{atom}summary", "")),
            link.get("href", "") if link is not None else "",
            _parse_date(entry.findtext(f"{atom}updated") or entry.findtext(f"{atom}published")),
        ))
    return out


def parse_espn(data: dict, league: str) -> list[Story]:
    out = []
    for a in data.get("articles", []):
        url = (a.get("links", {}).get("web", {}) or {}).get("href", "")
        out.append(Story(league, "ESPN API", a.get("headline", ""),
                         a.get("description", ""), url, _parse_date(a.get("published"))))
    return out


def score_story(story: Story, cfg: dict) -> Story:
    text = f"{story.title} {story.summary}"
    score, hits = 0, []
    for weight, phrases in cfg["keywords"].items():
        for p in phrases:
            if re.search(rf"(?<!\w){re.escape(p)}(?!\w)", text, re.IGNORECASE):
                score += int(weight)
                hits.append(p)
    for name in cfg.get("watchlist", []):
        if name.lower() in text.lower():
            score += cfg["news"].get("watchlist_boost", 2)
            hits.append(f"★{name}")
    story.score, story.hits = score, hits
    return story


def fetch_all(cfg: dict) -> list[Story]:
    stories: list[Story] = []
    for league, lc in enabled_leagues(cfg).items():
        try:
            data = get(f"https://site.api.espn.com/apis/site/v2/sports/{lc['espn']}/news",
                       params={"limit": 50}).json()
            stories += parse_espn(data, league)
        except Exception as e:  # one bad source never stops the run
            log.warning("ESPN API %s failed: %s", league, e)
        for feed in cfg.get("rss_feeds", []):
            url = feed["url"].format(league=league, LEAGUE=league.upper())
            try:
                stories += parse_rss(get(url).text, league, feed["name"])
            except Exception as e:
                log.warning("%s %s failed: %s", feed["name"], league, e)
    return stories


def select_new(stories: list[Story], cfg: dict, conn) -> list[Story]:
    """Score, filter by age/score, drop ones already alerted, remember the rest."""
    conn.execute("CREATE TABLE IF NOT EXISTS seen (uid TEXT PRIMARY KEY, ts TEXT)")
    cutoff = now_utc() - timedelta(hours=cfg["news"]["max_age_hours"])
    min_score = cfg["news"]["alert_min_score"]
    picked, uids = [], set()
    for s in stories:
        if not s.title or s.uid in uids:
            continue
        uids.add(s.uid)
        if s.published and s.published < cutoff:
            continue
        score_story(s, cfg)
        if s.score < min_score:
            continue
        if conn.execute("SELECT 1 FROM seen WHERE uid=?", (s.uid,)).fetchone():
            continue
        picked.append(s)
    conn.executemany("INSERT OR IGNORE INTO seen VALUES (?, ?)",
                     [(s.uid, now_utc().isoformat()) for s in picked])
    # keep the table small
    conn.execute("DELETE FROM seen WHERE ts < ?", ((now_utc() - timedelta(days=14)).isoformat(),))
    conn.commit()
    return sorted(picked, key=lambda s: -s.score)


def format_alerts(stories: list[Story]) -> list[str]:
    lines = []
    for s in stories:
        tag = "🚨" if s.score >= 6 else "⚠️"
        lines.append(f"{tag} [{s.league.upper()}] {s.title}\n"
                     f"   score {s.score} · {', '.join(s.hits[:5])} · {s.source}\n   {s.url}")
    return lines


def run(cfg: dict) -> list[str]:
    conn = open_db("news.db")
    stories = fetch_all(cfg)
    log.info("fetched %d stories", len(stories))
    return format_alerts(select_new(stories, cfg, conn))
