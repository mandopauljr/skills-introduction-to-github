"""Run with:  python -m edge news | odds | all"""
from __future__ import annotations

import argparse
import logging

from . import news, notify, odds
from .common import load_config, now_utc, write_report


def main() -> None:
    ap = argparse.ArgumentParser(description="Sports Edge Monitor")
    ap.add_argument("job", choices=["news", "odds", "all"])
    ap.add_argument("--config", default=None)
    ap.add_argument("--no-notify", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    cfg = load_config(args.config) if args.config else load_config()

    jobs = {"news": ("Breaking news & injuries", news.run),
            "odds": ("Line moves & value bets", odds.run)}
    for name in (["news", "odds"] if args.job == "all" else [args.job]):
        title, fn = jobs[name]
        lines = fn(cfg)
        stamp = now_utc().strftime("%Y-%m-%d %H:%M UTC")
        body = "\n\n".join(lines) if lines else "_Nothing new this run._"
        write_report(f"latest_{name}.md", f"## {title} — {stamp}\n\n{body}\n")
        print(f"{title}: {len(lines)} alert(s)")
        if not args.no_notify:
            notify.send(f"{title} ({len(lines)})", lines)


if __name__ == "__main__":
    main()
