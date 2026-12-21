# Scantography

NFL and NBA betting research: every team and roster, player props with hit rates and matchups,
a games board, best plays, a parlay builder and a slip checker, across sportsbooks,
prediction markets and pick'em apps.

- `site/` is the app (plain HTML, no build step). It reads `data.json` (stats) and `odds.json` (live odds).
- `scripts/build_data.py` builds `data.json` from public nflverse and sportsdataverse data.
- `scripts/fetch_odds.py` builds `odds.json` from The Odds API, paced to the plan's monthly credits.
- `.github/workflows/update.yml` runs both on a schedule and publishes the site to GitHub Pages.

## Settings

- Secret `ODDS_API_KEY`: your key from the-odds-api.com. Without it the app shows sample prices.
- Variable `ODDS_PAID` = `1` once you're on a paid plan: pulls every prop market and adds Caesars and Fanatics.
