"""Build tennis.json (players, ratings, results) for the app from ESPN's public tennis feed.

usage: build_tennis.py HISTORY.json.gz OUT.json NEW_HISTORY.json.gz
HISTORY holds every tour-level singles result so far; each run only asks for what changed since."""
import collections
import datetime as dt
import gzip
import json
import re
import sys
import urllib.request

API = 'https://site.api.espn.com/apis/site/v2/sports/tennis/%s/%s'
KEEP_DAYS = 730          # results shipped to the app
K0, SURFACE_WEIGHT = 200, .3
SCALE = {'M': .9, 'W': 1.0}

GRASS = ('Boss Open|HSBC Championships|Terra Wortmann|Libéma|Bad Homburg|Lexus|Mallorca|Berlin Tennis|Wimbledon|'
         'Hall of Fame|Veneto Open')
CLAY = ("Cordoba Open|Argentina Open|Rio Open|Chile Open|Clay Court|Hassan II|Lalla Meryem|Barcelona Open|BMW Open|"
        "Monte-Carlo|Mutua Madrid|Villa de Madrid|BNL|Geneva Open|Strasbourg|Roland Garros|Nordea|Swiss Open Gstaad|Umag|"
        "Generali|Hamburg|Estoril|Tiriac|Colsanitas|Charleston|Porsche|Rouen|Palermo|Iasi|Hungarian Grand Prix|"
        "Istanbul Open|Prague|Parma|Valencia|Solgiron|San Luis|Makarska|Brescia|Grado|Puglie|Calabria|Grand Est|Ljubljana|"
        "Montreux|Saint Malo|Megasaray|Clarins|Bancomat|Cali Open|LP Open|Tucum|Oeiras Open|Oeiras Jamor Ladies|Olympics|"
        "Auvergne")
# events whose surface isn't certain are left blank rather than guessed
UNSURE = ('Bolivia|Quito|DIRECTV|Curitiba|Engie|Río Ladies|Queretaro|Dubrovnik|Tolentino|Fontana|Rovereto|San Sebastian|'
          "Valle D|Samsun|Enka|Adana|Ankara|ATIK|Athens|Hellenic|Warsaw|Sables|Lisboa|Angola|Kia Open")


def surface(name):
    for pattern, s in ((UNSURE, ''), (GRASS, 'G'), (CLAY, 'C')):
        if re.search(pattern, name, re.I):
            return s
    return 'H'


def get(tour, path):
    req = urllib.request.Request(API % (tour, path), headers={'User-Agent': 'Mozilla/5.0', 'Accept-Encoding': 'gzip'})
    with urllib.request.urlopen(req, timeout=60) as r:
        body = r.read()
        if r.headers.get('Content-Encoding') == 'gzip':
            body = gzip.decompress(body)
    return json.loads(body)


def rows(feed, names):
    """[id, date, tour, surface, best of, event, round, winner, loser, [[w,l],...], finished]"""
    for ev in feed.get('events', []):
        for grouping in ev.get('groupings', []):
            slug = grouping['grouping']['slug']
            if 'singles' not in slug:
                continue
            tour = 'W' if slug.startswith('w') else 'M'
            for c in grouping['competitions']:
                status = c['status']['type']['name']
                two = c.get('competitors', [])
                if status not in ('STATUS_FINAL', 'STATUS_RETIRED') or len(two) != 2:
                    continue
                w, l = two if two[0].get('winner') else two[::-1]
                if not w.get('winner') or int(w['id']) <= 0 or int(l['id']) <= 0:
                    continue
                sets = [[int(a['value']), int(b['value'])] for a, b in zip(w.get('linescores', []), l.get('linescores', []))]
                if not sets:
                    continue
                for x in (w, l):
                    a = x['athlete']
                    flag = re.search(r'/countries/\d+/(\w+)\.png', (a.get('flag') or {}).get('href', ''))
                    names[x['id']] = [a['displayName'], flag.group(1).upper() if flag else '']
                rnd = c['round']['displayName']
                best = 5 if tour == 'M' and ev.get('major') and not rnd.startswith('Qual') else 3
                yield [c['id'], c['date'], tour, surface(ev['name']), best, ev['name'], rnd, w['id'], l['id'], sets,
                       int(status == 'STATUS_FINAL')]


def ratings(matches):
    """Elo-style strength, overall and by surface. A retirement counts half."""
    e, s, n, ns = {}, {}, collections.Counter(), collections.Counter()
    for _, _, _, sf, _, _, _, a, b, _, done in matches:
        ea, eb = e.setdefault(a, 1500), e.setdefault(b, 1500)
        g = 1 if done else .5
        up = 1 - 1 / (1 + 10 ** ((eb - ea) / 400))
        e[a] += g * K0 / (n[a] + 5) ** .4 * up
        e[b] -= g * K0 / (n[b] + 5) ** .4 * up
        if sf:
            sa, sb = s.setdefault((a, sf), ea), s.setdefault((b, sf), eb)
            up = 1 - 1 / (1 + 10 ** ((sb - sa) / 400))
            s[a, sf] += g * K0 / (ns[a, sf] + 5) ** .4 * up
            s[b, sf] -= g * K0 / (ns[b, sf] + 5) ** .4 * up
            ns[a, sf] += 1
            ns[b, sf] += 1
        n[a] += 1
        n[b] += 1
    return e, s, n


def main():
    old, out, new = sys.argv[1:4]
    hist = json.load(gzip.open(old, 'rt'))
    names, by_id = hist['names'], {m[0]: m for m in hist['matches']}
    today = dt.datetime.now(dt.timezone.utc).date()
    start = dt.date.fromisoformat(hist['through']) - dt.timedelta(days=10)
    failed = 0
    while start <= today:
        end = min(start + dt.timedelta(days=30), today + dt.timedelta(days=1))
        for tour in ('atp', 'wta'):
            try:
                feed = get(tour, 'scoreboard?limit=1000&dates=%s-%s' % (start.strftime('%Y%m%d'), end.strftime('%Y%m%d')))
                for m in rows(feed, names):
                    by_id[m[0]] = m
            except Exception as err:          # keep the results we have and try again next run
                failed = 1
                print('tennis', tour, start, err)
        start = end + dt.timedelta(days=1)
    matches = sorted(by_id.values(), key=lambda m: (m[1], m[0]))
    through = hist['through'] if failed else today.isoformat()

    e, s, n = ratings(matches)
    ranks = {}
    for tour, t in (('atp', 'M'), ('wta', 'W')):
        for r in get(tour, 'rankings')['rankings'][0]['ranks']:
            i = r['athlete']['id']
            ranks[i] = [t, r['current'], int(r['points'])]
            names.setdefault(i, [r['athlete']['displayName'], ''])

    # tournaments that start in the next few weeks
    soon = {}
    for tour, t in (('atp', 'M'), ('wta', 'W')):
        try:
            feed = get(tour, 'scoreboard?limit=1000&dates=%s-%s' % (today.strftime('%Y%m%d'), (today + dt.timedelta(days=24)).strftime('%Y%m%d')))
        except Exception as err:
            print('tennis upcoming', tour, err)
            continue
        for ev in feed.get('events', []):
            kinds = {'W' if g['grouping']['slug'].startswith('w') else 'M' for g in ev.get('groupings', []) if 'singles' in g['grouping']['slug']}
            day = (dt.datetime.fromisoformat(ev['date'].replace('Z', '+00:00')) - dt.timedelta(hours=5)).date().isoformat()
            soon.setdefault(ev['name'], [day, set()])[1].update(kinds or {t})
    upcoming = sorted([n, d, ''.join(sorted(k))] for n, (d, k) in soon.items())
    upcoming.sort(key=lambda x: x[1])

    since = (today - dt.timedelta(days=KEEP_DAYS)).isoformat()
    recent = [m for m in matches if m[1] >= since]
    ids = set(ranks) | {i for m in recent for i in (m[7], m[8])}
    tour_of = {i: m[2] for m in matches for i in (m[7], m[8])}
    players = {}
    for i in ids:
        r = ranks.get(i)
        players[i] = {'n': names[i][0], 'c': names[i][1], 't': r[0] if r else tour_of[i], 'k': n[i]}
        if r:
            players[i].update(r=r[1], pts=r[2])
        if i in e:
            players[i]['e'] = [round(e[i])] + [round(s[i, x]) if (i, x) in s else 0 for x in 'HCG']
    events = sorted({m[5] for m in recent})
    rounds = sorted({m[6] for m in recent})
    ei, ri = {x: k for k, x in enumerate(events)}, {x: k for k, x in enumerate(rounds)}
    json.dump({'through': through, 'updated': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
               'scale': SCALE, 'sw': SURFACE_WEIGHT, 'players': players, 'events': events, 'next': upcoming,
               'surf': {x: surface(x) for x in set(events) | set(soon)}, 'rounds': rounds,
               # date, surface, best of, event, round, winner, loser, score, finished
               'matches': [[m[1][2:10], m[3], m[4], ei[m[5]], ri[m[6]], m[7], m[8], ' '.join('%d-%d' % tuple(x) for x in m[9]), m[10]]
                           for m in recent]},
              open(out, 'w'), separators=(',', ':'), ensure_ascii=False)
    with gzip.open(new, 'wt') as f:
        json.dump({'through': through, 'names': names, 'matches': matches}, f, separators=(',', ':'), ensure_ascii=False)
    print('tennis: %d results, %d players, through %s' % (len(matches), len(players), through))


if __name__ == '__main__':
    main()
