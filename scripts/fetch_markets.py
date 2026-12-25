"""Merge prediction market prices into site/odds.json. No key or quota needed.

Polymarket: moneyline, spread, total and NBA player props.
Kalshi: moneyline, NBA double-doubles and triple-doubles.
Only games that haven't started are priced. Lines from games that just started are kept in `tip` for the live view.
"""
import datetime, json, re, sys, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

from fetch_odds import norm

MAIN_BOOKS = ('DK', 'FD', 'MGM', 'CZR', 'FAN', 'BR', 'ESPN', 'HR')
OUT = sys.argv[1] if len(sys.argv) > 1 else 'site/odds.json'
DATA = sys.argv[2] if len(sys.argv) > 2 else 'site/data.json'
GAMMA = 'https://gamma-api.polymarket.com'
KALSHI = 'https://external-api.kalshi.com/trade-api/v2'
PM_TAG = {'NBA': 745, 'NFL': 450}
KAL_SERIES = {'NBA': 'KXNBAGAME', 'NFL': 'KXNFLGAME'}
# Kalshi's team codes where they differ from ours
KAL_CODE = {'NBA': {'NY': 'NYK', 'GS': 'GSW', 'SA': 'SAS', 'NO': 'NOP', 'UTAH': 'UTA', 'WSH': 'WAS'}, 'NFL': {'JAX': 'JAC'}}
# yes-or-no player markets, by the app's stat key
KAL_YESNO = {'dd': 'KXNBA2D', 't3': 'KXNBA3D'}
PM_PROPS = {'points': 'pts', 'rebounds': 'reb', 'assists': 'ast', 'threes': '3pm', 'steals': 'stl', 'blocks': 'blk'}
WINDOW = {'NBA': datetime.timedelta(hours=36), 'NFL': datetime.timedelta(days=8)}
MAX_SPREAD = 0.10       # skip markets nobody is really quoting
MAX_OFF = 0.20          # a main line trades near even money; skip far-off alternate lines
ISO = '%Y-%m-%dT%H:%M:%SZ'


def get(url, **params):
    if params:
        url += '?' + urllib.parse.urlencode(params, doseq=True)
    req = urllib.request.Request(url, headers={'User-Agent': 'scantography-odds/1.0', 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def american(p):
    return -round(p / (1 - p) * 100) if p >= .5 else round((1 - p) / p * 100)


def quote(m):
    """American prices to buy each outcome now, plus the midpoint, or None if the market is too thin."""
    bid, ask = m.get('bestBid'), m.get('bestAsk')
    if not bid or not ask or not 0 < bid < ask < 1 or ask - bid > MAX_SPREAD:
        return None
    return american(ask), american(1 - bid), (bid + ask) / 2


def nickname_map(data, sp):
    """Markets use nicknames ("Lakers"); our NBA names include the city."""
    names = [(norm(name), ab) for ab, (name, _color) in data[sp]['teams'].items()]
    def find(nick):
        n = norm(nick)
        return next((ab for name, ab in names if name == n or name.endswith(' ' + n)), None)
    return find


def polymarket_game(ev, a, h, find):
    book, props, ids = {}, {}, {}
    best = {}      # how far from even money the chosen line is
    for m in ev.get('markets', []):
        kind = m.get('sportsMarketType')
        q = quote(m)
        if not q or m.get('closed') or not m.get('acceptingOrders', True):
            continue
        first, second, mid = q
        outs = json.loads(m['outcomes'])
        off = abs(mid - .5)
        if kind == 'moneyline':
            t0 = find(outs[0])
            if {t0, find(outs[1])} == {a, h}:
                book['ml'] = [first, second] if t0 == a else [second, first]
                ids['ml'] = m['id']
        elif kind == 'spreads' and m.get('line') is not None:
            t0 = find(outs[0])
            if t0 in (a, h) and off < best.get('sp', MAX_OFF):
                best['sp'] = off
                ids['sp'] = m['id']
                book['sp'] = [m['line'], second, first] if t0 == h else [-m['line'], first, second]
        elif kind == 'totals' and m.get('line') is not None and outs[0] == 'Over':
            if off < best.get('tot', MAX_OFF):
                best['tot'] = off
                ids['tot'] = m['id']
                book['tot'] = [m['line'], first, second]
        elif kind in PM_PROPS and m.get('line') is not None and ':' in m['question']:
            key = (norm(m['question'].split(':')[0]), PM_PROPS[kind])
            if off < best.get(key, MAX_OFF):
                best[key] = off
                ids[key] = m['id']
                props[key] = [m['line'], first, second]
    return book, props, list(ids.values())


def polymarket(sp, find, now, add_book, add_prop, watch):
    listing = get(GAMMA + '/markets', limit=100, closed='false', sports_market_types='moneyline', tag_id=PM_TAG[sp],
                  order='gameStartTime', ascending='true')
    todo = []
    for m in listing:
        if not m.get('gameStartTime'):
            continue
        t = datetime.datetime.fromisoformat(m['gameStartTime'])
        outs = json.loads(m['outcomes'])
        a, h = find(outs[0]), find(outs[1])
        if a and h and now < t < now + WINDOW[sp]:
            todo.append((m['slug'], a, h, t))

    def one(x):
        try:
            return x, get(GAMMA + '/events', slug=x[0])
        except Exception as e:
            print('polymarket', x[0], 'failed:', e)
            return x, []
    games = lines = 0
    with ThreadPoolExecutor(3) as ex:
        for (slug, a, h, t), evs in ex.map(one, todo):
            for ev in evs:
                book, props, ids = polymarket_game(ev, a, h, find)
                if ids:
                    watch.append({'a': a, 'h': h, 't': t.astimezone(datetime.timezone.utc).strftime(ISO), 'ids': ids})
                if book:
                    add_book(sp, a, h, t, 'PM', book)
                    games += 1
                for (who, stat), v in props.items():
                    add_prop(sp, who, stat, t, 'PM', v)
                    lines += 1
    print(f'Polymarket {sp}: {games} games, {lines} player props')


def kalshi_open(series):
    markets, cursor = [], ''
    for _ in range(5):
        d = get(KALSHI + '/markets', series_ticker=series, status='open', limit=1000, cursor=cursor)
        markets += d.get('markets') or []
        cursor = d.get('cursor')
        if not cursor:
            break
    return markets


def kalshi_yesno(data, now, add_prop):
    """Double-double and triple-double prices, for games that haven't started."""
    sp, start = 'NBA', {}
    for a, h, et, done in data[sp]['games']:
        t = datetime.datetime.fromisoformat(et).replace(tzinfo=ZoneInfo('America/New_York'))
        if t > now:
            start[f"{t.strftime('%y%b%d').upper()}{KAL_CODE[sp].get(a, a)}{KAL_CODE[sp].get(h, h)}"] = t
    for stat, series in KAL_YESNO.items():
        n, markets = 0, kalshi_open(series)
        for m in markets:
            t = start.get(m['event_ticker'].split('-', 1)[1])
            yes, no = float(m.get('yes_ask_dollars') or 0), float(m.get('no_ask_dollars') or 0)
            who = norm(m.get('yes_sub_title') or m.get('no_sub_title') or '')
            if t and who and .02 < yes < .98 and .02 < no < .98 and yes + no < 1 + MAX_SPREAD:
                add_prop(sp, who, stat, t, 'KAL', [.5, american(yes), american(no)])
                n += 1
        print(f'Kalshi {series}: {len(markets)} markets, {n} priced')


def kalshi(sp, data, now, add_book):
    markets = kalshi_open(KAL_SERIES[sp])
    price = {}
    for m in markets:
        ask = m.get('yes_ask_dollars')
        ask = float(ask) if ask is not None else (m.get('yes_ask') or 0) / 100
        if 0 < ask < 1:
            price[m['ticker']] = ask
    n = 0
    code = lambda t: KAL_CODE[sp].get(t, t)
    for a, h, et, done in data[sp]['games']:
        t = datetime.datetime.fromisoformat(et).replace(tzinfo=ZoneInfo('America/New_York'))
        if t <= now:
            continue
        ev = f"{KAL_SERIES[sp]}-{t.strftime('%y%b%d').upper()}{code(a)}{code(h)}"
        pa, ph = price.get(f'{ev}-{code(a)}'), price.get(f'{ev}-{code(h)}')
        if pa and ph and pa + ph < 1 + MAX_SPREAD:
            add_book(sp, a, h, t.astimezone(datetime.timezone.utc), 'KAL', {'ml': [american(pa), american(ph)]})
            n += 1
    print(f'Kalshi {sp}: {len(markets)} markets, {n} games matched')


def implied(o):
    return 100 / (o + 100) if o > 0 else -o / (100 - o)


def clean_prop(key, books):
    """Drop prices that can't be a book's main line: sides that don't add up, or a line far from the sportsbooks'."""
    keep = {}
    for b, x in books.items():
        if not key.endswith('|td') and (not x[1] or not x[2] or not .97 <= implied(x[1]) + implied(x[2]) <= 1.2):
            continue
        if key.endswith('|td') and not x[1]:
            continue
        keep[b] = x
    main = sorted(x[0] for b, x in keep.items() if b in MAIN_BOOKS)
    if not main:
        return {b: x for b, x in keep.items() if b not in ('NOV', 'PX')}
    if key.endswith('|td'):
        # every line is 0.5 here, so compare the price of a yes instead
        yes = sorted(implied(x[1]) for b, x in keep.items() if b in MAIN_BOOKS)
        mid = yes[len(yes) // 2]
        return {b: x for b, x in keep.items() if abs(implied(x[1]) - mid) <= max(.03, .25 * mid)}
    mid = main[len(main) // 2]
    return {b: x for b, x in keep.items() if abs(x[0] - mid) <= max(1.01, .2 * mid)}


def clean_game(books):
    """The same for spreads and totals."""
    for kind in ('sp', 'tot'):
        ok = {b: v[kind] for b, v in books.items() if v.get(kind) and v[kind][1] and v[kind][2]
              and .97 <= implied(v[kind][1]) + implied(v[kind][2]) <= 1.2}
        main = sorted(x[0] for b, x in ok.items() if b in MAIN_BOOKS) or sorted(x[0] for x in ok.values())
        for b, v in books.items():
            if kind in v and (b not in ok or abs(v[kind][0] - main[len(main) // 2]) > 4):
                del v[kind]
    return {b: v for b, v in books.items() if v}


def main():
    data = json.load(open(DATA))
    try:
        out = json.load(open(OUT))
    except (OSError, ValueError):
        out = {}
    now = datetime.datetime.now(datetime.timezone.utc)
    stamp = now.strftime(ISO)
    # sportsbook prices stay until the game starts; market prices are replaced on every run
    games = {}
    for sp in ('NBA', 'NFL'):
        for g in (out.get('games') or {}).get(sp, []):
            g['books'] = clean_game({b: v for b, v in g['books'].items() if b not in ('PM', 'KAL')})
            if g['t'] > stamp and g['books']:
                games[(sp, g['a'], g['h'], g['t'][:10])] = g
    # remember the last line from before each game, so the app can use it while the game is on
    old = (now - datetime.timedelta(hours=8)).strftime(ISO)
    tip = {k: v for k, v in (out.get('tip') or {}).items() if v[1] > old}
    for k, v in (out.get('props') or {}).items():
        lines = sorted(x[0] for x in v['b'].values() if x and x[0] is not None)
        if lines and old < v.get('t', '') <= stamp:
            tip[k] = [lines[len(lines) // 2], v['t']]
    props = {}
    for k, v in (out.get('props') or {}).items():
        v['b'] = clean_prop(k, {b: x for b, x in v['b'].items() if b not in ('PM', 'KAL')})
        if v.get('t', '') > stamp and v['b']:
            props[k] = v

    def add_book(sp, a, h, t, code, book):
        t = t.astimezone(datetime.timezone.utc).strftime(ISO)
        games.setdefault((sp, a, h, t[:10]), {'a': a, 'h': h, 't': t, 'books': {}})['books'][code] = book

    def add_prop(sp, who, stat, t, code, v):
        t = t.astimezone(datetime.timezone.utc).strftime(ISO)
        # a player can be priced for two games in the window; keep the sooner one
        ent = props.setdefault(f'{sp}|{who}|{stat}', {'t': t, 'b': {}})
        if t <= ent['t'] or not ent['b']:
            ent['t'] = t
            ent['b'][code] = v

    ok = False
    watch = {'NBA': [], 'NFL': []}      # the app re-reads these markets itself between runs
    for sp in ('NBA', 'NFL'):
        for name, run in (('Polymarket', lambda: polymarket(sp, nickname_map(data, sp), now, add_book, add_prop, watch[sp])),
                          ('Kalshi', lambda: kalshi(sp, data, now, add_book)),
                          ('Kalshi doubles', lambda: sp == 'NBA' and kalshi_yesno(data, now, add_prop))):
            try:
                run()
                ok = True
            except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
                print(name, sp, 'failed:', e)
    out['games'] = {sp: [g for (s, *_), g in sorted(games.items(), key=lambda kv: kv[1]['t']) if s == sp] for sp in ('NBA', 'NFL')}
    out['props'] = props
    out['tip'] = tip
    out['pm'] = watch
    if ok:
        out['markets'] = stamp
    json.dump(out, open(OUT, 'w'), separators=(',', ':'))
    print('wrote', OUT, len(props), 'props')


if __name__ == '__main__':
    main()
