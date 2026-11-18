"""Shared helpers: config loading, HTTP, and the SQLite state store."""
from __future__ import annotations

import logging
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import requests
import yaml

log = logging.getLogger("edge")

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "edge_config.yaml"
STATE_DIR = Path(os.environ.get("EDGE_STATE_DIR", ROOT / "state"))
REPORT_DIR = Path(os.environ.get("EDGE_REPORT_DIR", ROOT / "reports"))

HTTP = requests.Session()
HTTP.headers["User-Agent"] = "Mozilla/5.0 (compatible; SportsEdgeMonitor/1.0)"


def load_config(path: Path | str = DEFAULT_CONFIG) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def enabled_leagues(cfg: dict) -> dict:
    return {k: v for k, v in cfg["leagues"].items() if v.get("enabled", True)}


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def get(url: str, **kw) -> requests.Response:
    resp = HTTP.get(url, timeout=kw.pop("timeout", 20), **kw)
    resp.raise_for_status()
    return resp


def open_db(name: str) -> sqlite3.Connection:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(STATE_DIR / name)
    conn.row_factory = sqlite3.Row
    return conn


def write_report(name: str, text: str) -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORT_DIR / name
    path.write_text(text, encoding="utf-8")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:  # shows the report on the GitHub Actions run page
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    return path
