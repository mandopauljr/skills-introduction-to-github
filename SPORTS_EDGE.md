# Sports Edge Monitor

An always-on robot that watches sports news and betting lines and pings your phone when something matters.

| What it watches | How often | What you get |
|---|---|---|
| ESPN, CBS, RotoWire and Yahoo news and injury wires | Every 20 min | 🚨 / ⚠️ alerts for injuries, ruled-out players, QB changes, suspensions, trades, weather and similar news. Each story is scored, and stories about your watchlist teams get a boost. |
| Odds from every US sportsbook (via The Odds API) | 8am + 4pm CST | 💰 **Value bets**: a book is paying more than the fair, no-vig market price.<br>📈 **Line moves**: a spread moved 1+ pt, or a team's market win chance moved 4%+ since first seen. |

It runs free on GitHub Actions, so your computer can stay off. Each run's report also shows on the run's page in the **Actions** tab.

## Setup (about 10 minutes)

1. **Merge this branch into `main`.** GitHub only runs schedules from the main branch.
2. **Get a free odds key** at https://the-odds-api.com. The free plan gives 500 credits a month, and the default settings use about 360.
3. **Make an alert channel.** Pick one:
   - **Discord**: Server → Edit Channel → Integrations → Webhooks → New Webhook → Copy URL.
   - **Telegram**: message `@BotFather`, send `/newbot`, and copy the token. Send your bot any message, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy `chat.id`.
4. **Add secrets** in the repo: Settings → Secrets and variables → Actions → *New repository secret*:
   - `ODDS_API_KEY`
   - `DISCORD_WEBHOOK_URL` (or `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`)
5. **Test it**: Actions tab → *Edge - news & injuries* → **Run workflow**.

## Tuning (edit `edge_config.yaml`)

- `leagues`: turn leagues on or off. Turn off off-season leagues to save odds credits.
- `watchlist`: the teams and players you care about most.
- `keywords`: which phrases matter and how much each one scores.
- `news.alert_min_score`: raise it for fewer, bigger alerts.
- `odds.min_ev_percent`: raise it from 2.0 to 3–4 for only the strongest value spots.

## How to read a value alert

```
💰 [NFL] Bears @ Packers (Sun Nov 22 18:00Z)
   Bears +3.5 (spreads) -102 at BookX · fair -110 · EV +3.8% · 6 books
```

BookX pays -102 on a line the rest of the market prices at about -110. Over hundreds of bets, consistently getting better numbers than the market is the most reliable long-term edge. **It is not a guarantee on any single game.**

## Run locally

```bash
pip install -r requirements.txt
python -m pytest tests          # check the math
ODDS_API_KEY=xxx python -m edge all --no-notify   # reports land in reports/
```

## Notes

- GitHub pauses scheduled jobs in repos with no commits for 60 days. Make any small commit to restart them.
- Scheduled runs can start a few minutes late when GitHub is busy.
- Never put keys in files. This repo may be public, so keys go only in **Secrets**.
- Sports betting laws vary by state, and Texas has not legalized it as of this writing. This tool only gathers information. Bet legally and only what you can afford to lose.
