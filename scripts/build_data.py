import csv, json, collections, statistics, datetime, sys
import os, urllib.request
from zoneinfo import ZoneInfo
ET=ZoneInfo('America/New_York')
D=os.environ.get('DATA_DIR','/tmp/scan-data/')+'/'
os.makedirs(D,exist_ok=True)
SRC={'roster_2026.csv':'https://github.com/nflverse/nflverse-data/releases/download/rosters/roster_{Y}.csv',
 'stats_player_week_2026.csv':'https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_{Y}.csv',
 'games.csv':'https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv',
 'nba_box.csv':'https://github.com/sportsdataverse/sportsdataverse-data/releases/download/espn_nba_player_boxscores/player_box_{N}.csv',
 'nba_sched.csv':'https://github.com/sportsdataverse/sportsdataverse-data/releases/download/espn_nba_schedules/nba_schedule_{N}.csv'}
_now=datetime.datetime.now(ET)
NOW_ET=_now.strftime('%Y-%m-%dT%H:%M')   # a game that has tipped off is off the board, even if its result isn't posted yet
NFL_Y=_now.year if _now.month>=8 else _now.year-1   # NFL season year
NBA_Y=_now.year+1 if _now.month>=8 else _now.year   # NBA season is named by the year it ends
if not os.environ.get('SKIP_DOWNLOAD'):
    for f,u in SRC.items():
        url=u.format(Y=NFL_Y,N=NBA_Y)
        print('download',url,flush=True)
        urllib.request.urlretrieve(url,D+f)
out={}
# ---------- NFL ----------
NFLC={'ARI':('Cardinals','#97233F'),'ATL':('Falcons','#A71930'),'BAL':('Ravens','#241773'),'BUF':('Bills','#00338D'),'CAR':('Panthers','#0085CA'),'CHI':('Bears','#0B162A'),'CIN':('Bengals','#FB4F14'),'CLE':('Browns','#311D00'),'DAL':('Cowboys','#003594'),'DEN':('Broncos','#FB4F14'),'DET':('Lions','#0076B6'),'GB':('Packers','#203731'),'HOU':('Texans','#03202F'),'IND':('Colts','#002C5F'),'JAX':('Jaguars','#006778'),'KC':('Chiefs','#E31837'),'LV':('Raiders','#A5ACAF'),'LAC':('Chargers','#0080C6'),'LA':('Rams','#003594'),'MIA':('Dolphins','#008E97'),'MIN':('Vikings','#4F2683'),'NE':('Patriots','#002244'),'NO':('Saints','#D3BC8D'),'NYG':('Giants','#0B2265'),'NYJ':('Jets','#125740'),'PHI':('Eagles','#004C54'),'PIT':('Steelers','#FFB612'),'SF':('49ers','#AA0000'),'SEA':('Seahawks','#002244'),'TB':('Buccaneers','#D50A0A'),'TEN':('Titans','#4B92DB'),'WAS':('Commanders','#5A1414')}
games=[g for g in csv.DictReader(open(D+'games.csv')) if g['season']==str(NFL_Y) and g['game_type']=='REG']
def et(g):
    return g['gameday']+'T'+g['gametime']
upcoming=[g for g in games if g['result']=='' and g['away_score']=='' and et(g)>NOW_ET]
upcoming.sort(key=et)
nextg={}
for g in upcoming:
    for t,o,h in ((g['away_team'],g['home_team'],0),(g['home_team'],g['away_team'],1)):
        nextg.setdefault(t,(o,h,et(g),int(g['week'])))
slate_week=int(upcoming[0]['week']) if upcoming else 18
nfl_games=[[g['away_team'],g['home_team'],et(g),g['result']!='' or et(g)<=NOW_ET] for g in sorted(games,key=et) if int(g['week'])==slate_week]
ros={}
for r in csv.DictReader(open(D+'roster_2026.csv')):
    w=int(r['week'] or 0)
    if r['gsis_id'] and (r['gsis_id'] not in ros or w>=ros[r['gsis_id']][0]): ros[r['gsis_id']]=(w,r)
def num(x):
    try: return float(x)
    except: return 0.0
rows=list(csv.DictReader(open(D+'stats_player_week_2026.csv')))
logs=collections.defaultdict(list)
for r in rows: logs[r['player_id']].append(r)
OFF={'QB':['passyds','passtd','comp','att','int','rushyds'],'RB':['rushyds','carries','rushrec','rec','recyds','td'],'WR':['recyds','rec','tgt','td'],'TE':['recyds','rec','tgt','td'],'DEF':['tkl','sacks']}
def val(r,k):
    m={'passyds':'passing_yards','passtd':'passing_tds','comp':'completions','att':'attempts','int':'passing_interceptions','rushyds':'rushing_yards','carries':'carries','rec':'receptions','recyds':'receiving_yards','tgt':'targets','sacks':'def_sacks'}
    if k in m: return num(r[m[k]])
    if k=='rushrec': return num(r['rushing_yards'])+num(r['receiving_yards'])
    if k=='td': return num(r['rushing_tds'])+num(r['receiving_tds'])
    if k=='tkl': return num(r['def_tackles_solo'])+num(r['def_tackle_assists'])
def grp(p):
    if p in ('QB','RB','WR','TE'): return p
    if p=='FB': return 'RB'
    if p in ('DE','DT','NT','DL','LB','ILB','OLB','MLB','CB','S','FS','SS','DB','SAF'): return 'DEF'
    return None
players=[];seen=set()
# dvp: allowed per game by opponent vs position group
allow=collections.defaultdict(lambda:collections.defaultdict(float));gcount=collections.defaultdict(set)
for r in rows:
    g=grp(r['position'])
    if not g: continue
    for k in OFF[g]:
        allow[(r['opponent_team'],g,k)][r['game_id']]+=val(r,k)
dvp={}
for g,ks in OFF.items():
    for k in ks:
        teams=[(t,statistics.mean(allow[(t,g,k)].values()) if allow[(t,g,k)] else 0) for t in NFLC]
        teams.sort(key=lambda x:x[1])
        for i,(t,_) in enumerate(teams): dvp.setdefault(t,{}).setdefault(g,{})[k]=i+1
for pid,(w,r) in ros.items():
    if r['status'] not in ('ACT','RES','INA','DEV') : continue
    t=r['team'];
    if t not in NFLC: continue
    g=grp(r['position']) or r['position']
    L=sorted(logs.get(pid,[]),key=lambda x:int(x['week']))
    rec={'i':pid,'n':r['full_name'],'t':t,'p':r['position'],'g':g if g in OFF else None,'st':r['status']}
    if r.get('espn_id'): rec['e']=r['espn_id'].split('.')[0]   # for photos and injury status
    if L and g in OFF:
        rec['o']=[x['opponent_team'] for x in L];rec['w']=[int(x['week']) for x in L]
        rec['s']={k:[round(val(x,k),1) if k=='sacks' else int(val(x,k)) for x in L] for k in OFF[g]}
    players.append(rec);seen.add(pid)
out['NFL']={'teams':{k:[v[0],v[1]] for k,v in NFLC.items()},'games':nfl_games,'next':nextg,'dvp':dvp,'players':players,'label':'Week %d'%slate_week,'asof':'Week %d'%max(int(r['week']) for r in rows)}
# ---------- NBA ----------
box=[r for r in csv.DictReader(open(D+'nba_box.csv')) if r['season_type']=='2']
box.sort(key=lambda r:r['game_date_time'])
teams={}
for r in box:
    teams[r['team_abbreviation']]=[r['team_display_name'],'#'+r['team_color']]
bl=collections.defaultdict(list);last={}
for r in box:
    last[r['athlete_id']]=r
    if r['did_not_play']=='false' and r['minutes'] not in ('','0'): bl[r['athlete_id']].append(r)
NK=['pts','reb','ast','3pm','pra','pr','pa','ra','stl','blk']
def nv(r,k):
    p,rb,a=num(r['points']),num(r['rebounds']),num(r['assists'])
    return int({'pts':p,'reb':rb,'ast':a,'3pm':num(r['three_point_field_goals_made']),'pra':p+rb+a,'pr':p+rb,'pa':p+a,'ra':rb+a,'stl':num(r['steals']),'blk':num(r['blocks'])}[k])
def ng(p): return 'C' if p=='C' else ('G' if 'G' in p else 'F')
nallow=collections.defaultdict(lambda:collections.defaultdict(float))
for r in box:
    if r['did_not_play']=='false' and r['minutes'] not in ('','0'):
        for k in NK: nallow[(r['opponent_team_abbreviation'],ng(r['athlete_position_abbreviation']),k)][r['game_id']]+=nv(r,k)
ndvp={}
for g in 'GFC':
    for k in NK:
        ts=[(t,statistics.mean(nallow[(t,g,k)].values()) if nallow[(t,g,k)] else 0) for t in teams]
        ts.sort(key=lambda x:x[1])
        for i,(t,_) in enumerate(ts): ndvp.setdefault(t,{}).setdefault(g,{})[k]=i+1
# usage rate: the share of the team's plays a player finishes while on the floor
def load(r): return num(r['field_goals_attempted'])+.44*num(r['free_throws_attempted'])+num(r['turnovers'])
tload=collections.Counter();tmin=collections.Counter()
for r in box:
    if r['did_not_play']=='false':
        k=(r['game_id'],r['team_abbreviation']);tload[k]+=load(r);tmin[k]+=num(r['minutes'])
def usage(r):
    k=(r['game_id'],r['team_abbreviation']);d=num(r['minutes'])*tload[k]
    return round(100*load(r)*tmin[k]/5/d,1) if d else None
nplayers=[]
for aid,r in last.items():
    L=bl.get(aid,[])
    rec={'i':aid,'n':r['athlete_display_name'],'t':r['team_abbreviation'],'p':r['athlete_position_abbreviation'],'g':ng(r['athlete_position_abbreviation'])}
    if L:
        rec['o']=[x['opponent_team_abbreviation'] for x in L];rec['d']=[x['game_date'][5:] for x in L]
        rec['m']=round(statistics.mean(num(x['minutes']) for x in L),1)
        rec['mn']=[int(num(x['minutes'])) for x in L];rec['us']=[usage(x) for x in L]
        rec['s']={k:[nv(x,k) for x in L] for k in NK}
    nplayers.append(rec)
sched=list(csv.DictReader(open(D+'nba_sched.csv')))
def toet(s):
    d=datetime.datetime.strptime(s[:16],'%Y-%m-%dT%H:%M').replace(tzinfo=datetime.timezone.utc).astimezone(ET)
    return d.strftime('%Y-%m-%dT%H:%M')
fix={'UTAH':'UTAH'}
sch=[[x['away_abbreviation'],x['home_abbreviation'],toet(x['start_date']),x['status_type_completed']=='true' or toet(x['start_date'])<=NOW_ET] for x in sched if x['type_id'] in ('1','')]
sch.sort(key=lambda x:x[2])
today=_now.strftime('%Y-%m-%d')
nnext={}
for a,h,t,done in sch:
    if t[:10]>=today and not done:
        nnext.setdefault(a,(h,0,t,0));nnext.setdefault(h,(a,1,t,0))
pend=[g for g in sch if g[2][:10]>=today and not g[3]]
slate_day=pend[0][2][:10] if pend else today
ngames=[g for g in sch if g[2][:10]==slate_day]
out['NBA']={'teams':teams,'games':ngames,'next':nnext,'dvp':ndvp,'players':nplayers,'label':'Today' if slate_day==today else datetime.datetime.strptime(slate_day,'%Y-%m-%d').strftime('%a %b %-d'),'asof':max(r['game_date'] for r in box)}
json.dump(out,open(sys.argv[1],'w'),separators=(',',':'))
print({k:(len(v['players']),len(v['teams']),len(v['games']),sum(1 for p in v['players'] if 's' in p)) for k,v in out.items()})
print(set(t for g in ngames for t in g[:2])-set(teams))
# ---------- team game results ----------
def nfl_tg():
    tg=collections.defaultdict(list)
    for g in sorted(games,key=et):
        if g['result']=='' : continue
        a,h,asc,hsc=g['away_team'],g['home_team'],int(g['away_score']),int(g['home_score'])
        tg[a].append([h,asc,hsc,0]);tg[h].append([a,hsc,asc,1])
    return tg
def nba_tg():
    tg=collections.defaultdict(dict)
    for r in box:
        if r['team_score']=='' : continue
        tg[r['team_abbreviation']][r['game_id']]=(r['game_date_time'],[r['opponent_team_abbreviation'],int(r['team_score']),int(r['opponent_team_score']),1 if r['home_away']=='home' else 0])
    return {t:[v[1] for v in sorted(d.values())] for t,d in tg.items()}
out['NFL']['tg']=nfl_tg();out['NBA']['tg']=nba_tg()
json.dump(out,open(sys.argv[1],'w'),separators=(',',':'))
print('tg',len(out['NFL']['tg']),len(out['NBA']['tg']),out['NBA']['tg']['NY'][-3:],out['NFL']['tg']['DET'][-2:])
