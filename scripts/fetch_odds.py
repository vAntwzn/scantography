"""Pull live odds from The Odds API into site/odds.json.

Game lines (moneyline, spread, total) come first; player props are filled in
with whatever credits are left, paced so the monthly quota lasts until the
month resets. Needs the ODDS_API_KEY environment variable.

The workflow calls this every few minutes. It only spends credits when a pull is
due: once a day on the free plan, or ODDS_RUNS_PER_DAY times a day.
"""
import calendar, datetime, json, os, re, sys, unicodedata, urllib.parse, urllib.request

KEY = os.environ.get('ODDS_API_KEY', '').strip()
OUT = sys.argv[1] if len(sys.argv) > 1 else 'site/odds.json'
DATA = sys.argv[2] if len(sys.argv) > 2 else 'site/data.json'
PAID = os.environ.get('ODDS_PAID') == '1'
RUNS_PER_DAY = int(os.environ.get('ODDS_RUNS_PER_DAY') or (144 if PAID else 1))
DAILY_AT = 21                                           # UTC hour of the one daily pull, 4 PM Eastern in winter
RESERVE = int(os.environ.get('ODDS_RESERVE', '10'))     # credits never spent
API = 'https://api.the-odds-api.com/v4'

SPORTS = {'NBA': 'basketball_nba', 'NFL': 'americanfootball_nfl'}
# Our book codes <- The Odds API bookmaker keys. Ten or fewer keys count as one region.
LINE_BOOKS = {'draftkings': 'DK', 'fanduel': 'FD', 'betmgm': 'MGM', 'betrivers': 'BR', 'espnbet': 'ESPN',
              'hardrockbet': 'HR', 'kalshi': 'KAL', 'polymarket': 'PM', 'novig': 'NOV', 'prophetx': 'PX'}
PROP_BOOKS = {'prizepicks': 'PP', 'underdog': 'UD', 'pick6': 'P6', 'draftkings': 'DK', 'fanduel': 'FD',
              'betmgm': 'MGM', 'kalshi': 'KAL', 'polymarket': 'PM', 'novig': 'NOV', 'prophetx': 'PX'}
# Paid-plan books, used when ODDS_PAID=1
PAID_EXTRA = {'williamhill_us': 'CZR', 'fanatics': 'FAN'}
PROP_MARKETS = {
    'NBA': {'player_points': 'pts', 'player_rebounds': 'reb', 'player_assists': 'ast', 'player_threes': '3pm',
            'player_points_rebounds_assists': 'pra', 'player_steals': 'stl', 'player_blocks': 'blk'},
    'NFL': {'player_pass_yds': 'passyds', 'player_pass_tds': 'passtd', 'player_rush_yds': 'rushyds',
            'player_reception_yds': 'recyds', 'player_receptions': 'rec', 'player_rush_reception_yds': 'rushrec',
            'player_anytime_td': 'td', 'player_tackles_assists': 'tkl', 'player_sacks': 'sacks'},
}
# On the free plan only the most-bet props are pulled, to save credits.
FREE_PROP_MARKETS = {'NBA': ['player_points', 'player_rebounds', 'player_assists', 'player_threes'],
                     'NFL': ['player_pass_yds', 'player_rush_yds', 'player_reception_yds', 'player_anytime_td']}

state = {'remaining': None, 'used': None, 'spent': 0}


def get(path, **params):
    params['apiKey'] = KEY
    url = f'{API}{path}?{urllib.parse.urlencode(params)}'
    req = urllib.request.Request(url, headers={'User-Agent': 'scantography-odds/1.0'})
    with urllib.request.urlopen(req, timeout=40) as r:
        h = r.headers
        if h.get('x-requests-remaining') is not None:
            state['remaining'] = float(h['x-requests-remaining'])
            state['used'] = float(h.get('x-requests-used') or 0)
            state['spent'] += float(h.get('x-requests-last') or 0)
        return json.load(r)


def norm(s):
    s = unicodedata.normalize('NFD', s).encode('ascii', 'ignore').decode().lower()
    s = re.sub(r'[^a-z0-9 ]', ' ', s)
    s = re.sub(r'\b(jr|sr|ii|iii|iv)\b', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


def implied(o):
    return 100 / (o + 100) if o > 0 else -o / (100 - o)


def main_pair(outcomes, one, two):
    """[line, price one, price two] for a book's main line.

    Exchanges list many alternate lines at once, so sides are paired by line, and the pair
    closest to even money with a believable total is the main one. None if there isn't one.
    """
    by = {}
    for side, point, price in outcomes:
        if point is not None and price:
            by.setdefault(point, {})[side] = price
    best = None
    for point, d in by.items():
        if one in d and two in d:
            p, q = implied(d[one]), implied(d[two])
            if .97 <= p + q <= 1.2 and (best is None or abs(p - q) < best[0]):
                best = (abs(p - q), [point, d[one], d[two]])
    return best and best[1]


def team_map(data, sp):
    teams = data[sp]['teams']
    m = {}
    for ab, (name, _c) in teams.items():
        m[norm(name)] = ab
    def find(full):
        n = norm(full)
        if n in m:
            return m[n]
        for k, ab in m.items():            # NFL names are stored as nicknames ("Lions")
            if n.endswith(' ' + k) or n == k:
                return ab
        return None
    return find


def due(last, now):
    """True when it's time to spend credits again. `last` is the previous pull's timestamp, if any."""
    if not last:
        return True
    last = datetime.datetime.strptime(last, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=datetime.timezone.utc)
    if RUNS_PER_DAY > 1:
        return now - last >= datetime.timedelta(minutes=1440 / RUNS_PER_DAY - 2)
    slot = now.replace(hour=DAILY_AT, minute=0, second=0, microsecond=0)
    if slot > now:
        slot -= datetime.timedelta(days=1)
    return last < slot


def main():
    if not KEY:
        print('No ODDS_API_KEY set; skipping live odds.')
        return
    paid = PAID
    data = json.load(open(DATA))
    try:
        prev = json.load(open(OUT))      # the workflow puts the last published odds.json here
    except (OSError, ValueError):
        prev = {}
    now = datetime.datetime.now(datetime.timezone.utc)
    if not due(prev.get('updated'), now):
        print('Sportsbook odds are current; next pull is not due yet.')
        return
    out = {'updated': now.strftime('%Y-%m-%dT%H:%M:%SZ'), 'games': {}, 'props': {}, 'books': {}}
    # keep props from earlier runs for games that haven't started
    started = {}
    for k, v in (prev.get('props') or {}).items():
        if v.get('t', '') > now.strftime('%Y-%m-%dT%H:%M:%SZ'):
            out['props'][k] = v
        elif v.get('t'):
            started[k] = v      # fetch_markets.py turns these into `tip`, the line from before the game
    out['props'].update(started)
    out['tip'] = prev.get('tip') or {}

    line_books = dict(LINE_BOOKS)
    prop_books = dict(PROP_BOOKS)
    if paid:
        line_books.update(PAID_EXTRA)
    events = {}
    for sp, key in SPORTS.items():
        horizon = now + datetime.timedelta(hours=36 if sp == 'NBA' else 24 * 7)
        try:
            evs = get(f'/sports/{key}/odds', bookmakers=','.join(list(line_books)[:20]),
                      markets='h2h,spreads,totals', oddsFormat='american',
                      commenceTimeFrom=now.strftime('%Y-%m-%dT%H:%M:%SZ'),
                      commenceTimeTo=horizon.strftime('%Y-%m-%dT%H:%M:%SZ'))
        except Exception as e:
            print(sp, 'game lines failed:', e)
            continue
        find = team_map(data, sp)
        games = []
        for ev in evs:
            a, h = find(ev['away_team']), find(ev['home_team'])
            if not a or not h:
                print('unmatched teams', ev['away_team'], ev['home_team'])
                continue
            g = {'a': a, 'h': h, 't': ev['commence_time'], 'books': {}}
            for bk in ev.get('bookmakers', []):
                code = line_books.get(bk['key'])
                if not code:
                    continue
                b = {}
                for mk in bk.get('markets', []):
                    o = {norm(x['name']): x for x in mk['outcomes']}
                    if mk['key'] == 'h2h':
                        b['ml'] = [o.get(norm(ev['away_team']), {}).get('price'), o.get(norm(ev['home_team']), {}).get('price')]
                    elif mk['key'] == 'spreads':
                        home = norm(ev['home_team'])      # keyed by the home team's line
                        v = main_pair([('h', x.get('point'), x.get('price')) if norm(x['name']) == home else
                                       ('a', None if x.get('point') is None else -x['point'], x.get('price'))
                                       for x in mk['outcomes']], 'a', 'h')
                        if v:
                            b['sp'] = v
                    elif mk['key'] == 'totals':
                        v = main_pair([(norm(x['name']), x.get('point'), x.get('price')) for x in mk['outcomes']], 'over', 'under')
                        if v:
                            b['tot'] = v
                if b:
                    g['books'][code] = b
            games.append(g)
            events[ev['id']] = (sp, ev['commence_time'], a, h)
        out['games'][sp] = games
        print(sp, len(games), 'games with live lines')

    # pace the props: what's left this month, spread over the runs left this month
    rem = state['remaining'] if state['remaining'] is not None else 0
    days_left = calendar.monthrange(now.year, now.month)[1] - now.day + 1
    line_cost = 6 * (2 if paid and len(line_books) > 10 else 1)
    runs_left = RUNS_PER_DAY * days_left
    # keep enough for game lines on every run left this month, share the rest evenly
    budget = max(0, (rem - RESERVE - line_cost * (runs_left - 1)) / runs_left)
    print(f'credits remaining {rem:.0f}; props budget this run {budget:.0f}')
    spent_before = state['spent']
    # games whose props are oldest go first, then the soonest to start
    pulled = {k: v for k, v in (prev.get('pulled') or {}).items() if k in events}
    order = sorted(events.items(), key=lambda kv: (pulled.get(kv[0], ''), kv[1][1]))
    for eid, (sp, t, a, h) in order:
        mkeys = list(PROP_MARKETS[sp]) if paid else FREE_PROP_MARKETS[sp]
        if state['spent'] - spent_before + len(mkeys) > budget:
            break
        try:
            ev = get(f'/sports/{SPORTS[sp]}/events/{eid}/odds', bookmakers=','.join(prop_books),
                     markets=','.join(mkeys), oddsFormat='american')
        except Exception as e:
            print('props failed', a, h, e)
            continue
        pulled[eid] = out['updated']
        n = 0
        for bk in ev.get('bookmakers', []):
            code = prop_books.get(bk['key'])
            if not code:
                continue
            for mk in bk.get('markets', []):
                stat = PROP_MARKETS[sp].get(mk['key'])
                if not stat:
                    continue
                by = {}
                for x in mk['outcomes']:
                    who = x.get('description') or ''
                    if not who:
                        continue
                    d = by.setdefault(norm(who), {'all': []})
                    side = norm(x['name'])
                    if stat == 'td':
                        if x.get('point') not in (None, 0.5):
                            continue
                        d['line'] = 0.5
                        d['over' if side in ('yes', 'over') else 'under'] = x.get('price')
                    else:
                        d['all'].append((side, x.get('point'), x.get('price')))
                for who, d in by.items():
                    v = main_pair(d['all'], 'over', 'under')
                    if v:
                        d['line'], d['over'], d['under'] = v
                    if 'line' not in d:
                        continue
                    key = f'{sp}|{who}|{stat}'
                    ent = out['props'].setdefault(key, {'t': t, 'b': {}})
                    ent['t'] = t
                    ent['b'][code] = [d['line'], d.get('over'), d.get('under')]
                    n += 1
        print(f'props {sp} {a}@{h}: {n} lines')
    if not any(out['games'].values()) and state['remaining'] is None:
        print('The Odds API did not answer; keeping the last odds.')
        return
    out['pulled'] = pulled
    out['credits'] = {'remaining': state['remaining'], 'spent_this_run': state['spent']}
    json.dump(out, open(OUT, 'w'), separators=(',', ':'))
    print('wrote', OUT, 'credits left', state['remaining'])


if __name__ == '__main__':
    main()
