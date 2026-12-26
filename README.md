# Scantography

NFL and NBA betting research: every team and roster, player props with hit rates and matchups,
a games board, best plays, a parlay builder and a slip checker, across sportsbooks,
prediction markets and pick'em apps.

- `site/` is the app (plain HTML, no build step). It reads `data.json` (stats) and `odds.json` (prices).
  While it's open it also reads scores, box scores and DraftKings game lines from ESPN's public feed:
  every 30 seconds during games (every 60 when more than four are on), every minute otherwise. That feed is unofficial and could change.
- Injury status and player photos come straight from ESPN's public feed in the browser; initials show when a photo is missing.
- Props for games in progress show each player's stats so far, a projected finish and the chance of going over or under. The model uses the season rate,
  this game so far, time left and the score margin. It was fitted to 2025-26 play-by-play and checked on 2026-27 games. Interceptions and sacks are left out.
  Lines are the last ones from before the game (`tip` in `odds.json`) or estimates; there are no live sportsbook prices.
- `site/sim.js` is the game simulator: 10,000 possession-by-possession (NBA) or play-by-play (NFL) runs, in a Web Worker.
  It starts from season scoring blended with the betting line, minus injured players, or from the live score and clock.
- The Ask page is a rule-based helper inside `site/index.html`: it matches questions to players, teams, stats and lines and answers from the same data. No AI service is involved.
  Slip photos are read on the device with Tesseract.js (`site/ocr/`, Apache-2.0, loaded only when a photo is picked).
  Tennis slips work too: each match is looked up on Polymarket, which also covers the small ITF events, and picks with no second price say "Not checked".
- Player pages compare a line with others at the same position: how similar players did against the same opponent, and any players you add (kept on the device).
- `scripts/build_data.py` builds `data.json` from public nflverse and sportsdataverse data. Those sources publish about once a day.
- Double-doubles and triple-doubles come from the game logs, with Kalshi prices when it lists them. The chance is based on how high a player's
  second (or third) best stat usually gets. Anytime touchdowns blend how often a player scores with their touches.
- NBA minutes and usage rate are in `data.json` (`mn`, `us`). Recent minutes shift a line a little. Usage doesn't: back-tested on 2025-26 and
  2026-27, it made the percentages less accurate.
- `scripts/build_tennis.py` builds `tennis.json` (men's and women's tour results, rankings and surface ratings) from ESPN's public feed.
  It adds new results to the published `tennis_hist.json.gz`; `data/tennis_seed.json.gz` is the starting copy. The page turns the
  ratings into win, games, spread and set chances, and looks up Polymarket prices for a matchup when it lists one.
  Checked on 2026 matches it hadn't seen: the favorite won 63% of the time. There are no ace, serve or injury numbers.
- `scripts/fetch_markets.py` adds Polymarket and Kalshi prices to `odds.json`. No key needed.
- `scripts/fetch_odds.py` adds sportsbook odds from The Odds API, only when a pull is due, paced to the plan's monthly credits.
- Every line and price shown is from a real book or market. When there isn't one, the number is labeled ESTIMATE (from the player's average) and has no price.
  A number typed or stepped to that no book has is labeled too.
- When a prop has real prices, its chance starts from the books' own number (their cut removed) and the game-log model moves it only a little.
  Game lines count for 85% of a projection. Lines that don't add up, or sit far from the sportsbooks', are dropped in `fetch_markets.py`.
- `.github/workflows/update.yml` runs all of them on a 5-minute schedule and publishes the site to GitHub Pages.
  GitHub skips many scheduled runs, so about one an hour is normal. It also turns the schedule off after 60 days without repository activity
  (turn it back on in the Actions tab).

## Settings

- Secret `ODDS_API_KEY`: your key from the-odds-api.com. Without it there are no sportsbook player props, only prediction market prices and DraftKings game lines.
- Variable `ODDS_PAID` = `1` once you're on a paid plan: pulls every prop market and adds Caesars and Fanatics.
- Variable `ODDS_RUNS_PER_DAY`: how many times a day to pull sportsbook odds. Defaults to 1, or 144 when `ODDS_PAID` is `1`.
- The app re-reads the Polymarket markets listed in `odds.json` (`pm`) about every 5 minutes, so those prices don't wait for the next scheduled run.
- Each deploy stamps a version from the page's contents into `version.txt`; open apps compare it and switch to the new version.
