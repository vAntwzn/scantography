/* Scantography game simulator.
   Plays a game possession by possession (NBA) or play by play (NFL), many times over.
   Works in the page, in a Web Worker and in Node. Every run has its own seed, so any run can be replayed. */
(function (root) {
'use strict';
const KEYS = {
  NBA: ['pts', 'reb', 'ast', '3pm', 'stl', 'blk'],
  NFL: ['passyds', 'passtd', 'comp', 'att', 'int', 'rushyds', 'carries', 'rec', 'recyds', 'tgt', 'td', 'tkl', 'sacks'],
};
const COMBO = {
  NBA: { pra: ['pts', 'reb', 'ast'], pr: ['pts', 'reb'], pa: ['pts', 'ast'], ra: ['reb', 'ast'] },
  NFL: { rushrec: ['rushyds', 'recyds'] },
};
const REG = { NBA: 2880, NFL: 3600 };
const SD = { NBA: 12.5, NFL: 13.2 };
const HCA = { NBA: 2.4, NFL: 1.6 };
const mean = a => a.length ? a.reduce((x, y) => x + y, 0) / a.length : 0;
const clamp = (x, a, b) => x < a ? a : x > b ? b : x;
function rngOf(seed) {
  let a = seed | 0;
  return () => { a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
}
const gauss = r => Math.sqrt(-2 * Math.log(1 - r())) * Math.cos(6.283185307 * r());
const erf = x => { const s = Math.sign(x); x = Math.abs(x); const t = 1 / (1 + .3275911 * x); return s * (1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - .284496736) * t + .254829592) * t * Math.exp(-x * x)); };
const Phi = x => .5 * (1 + erf(x / Math.SQRT2));
const nameKey = x => x.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9 ]/g, ' ').replace(/\b(jr|sr|ii|iii|iv)\b/g, ' ').replace(/\s+/g, ' ').trim();

/* ---------- turn season data into a game to simulate ---------- */
function teamMeans(S, sp, a, h) {
  const r = t => { const g = S.tg[t] || []; return g.length ? { f: mean(g.map(x => x[1])), a: mean(g.map(x => x[2])) } : null; };
  const A = r(a), H = r(h);
  if (!A || !H) return null;
  return [(A.f + H.a) / 2 - HCA[sp] / 2, (H.f + A.a) / 2 + HCA[sp] / 2];
}
/* opt.line {hs, tot}: the real betting line. opt.out: Set of ESPN ids and "TEAM|name" for players ruled out.
   opt.live {score:[a,h], rem, per, poss, down, togo, yl, box}: start from here instead of the opening tip. */
function build(S, sp, a, h, opt = {}) {
  const m = teamMeans(S, sp, a, h);
  if (!m) return null;
  let src = 'model';
  if (opt.line && opt.line.hs != null && opt.line.tot != null) {
    const { hs, tot } = opt.line, k = .65;           // the market knows about injuries and form that season averages miss
    m[0] = (1 - k) * m[0] + k * (tot + hs) / 2;
    m[1] = (1 - k) * m[1] + k * (tot - hs) / 2;
    src = 'blend';
  }
  const live = opt.live || null, frac = live ? clamp(1 - live.rem / REG[sp], 0, 1) : 0;
  const box = p => live && live.box && live.box[sp === 'NBA' ? p.i : p.t + '|' + nameKey(p.n)];
  const out = p => opt.out && (opt.out.has(String(p.i)) || opt.out.has(p.t + '|' + nameKey(p.n)));
  const team = t => {
    const all = S.players.filter(p => p.t === t);
    const list = (sp === 'NBA' ? nbaRotation : nflDepth)(all.filter(p => !out(p) || box(p)), box, frac);
    return { t, players: list.map(x => ({ ...x, cur: live ? KEYS[sp].map(k => (box(x.p) || {})[k] || 0) : null })).map(({ p, ...x }) => ({ key: p.key, id: p.i, n: p.n, pos: p.p, ...x })) };
  };
  const g = { sp, a, h, mean: m, src, teams: [team(a), team(h)], live: live && { score: live.score, rem: live.rem, per: live.per, poss: live.poss, down: live.down, togo: live.togo, yl: live.yl } };
  return g.teams.every(t => t.players.length >= (sp === 'NBA' ? 5 : 3)) ? g : null;
}
function nbaRotation(all, box, frac) {
  const c = {};
  for (const p of all) if (p.s) for (const d of p.d.slice(-6)) c[d] = (c[d] || 0) + 1;
  const ord = d => { const [mo, dy] = d.split('-').map(Number); return (mo < 8 ? mo + 12 : mo) * 32 + dy; };
  const recent = new Set(Object.keys(c).filter(d => c[d] >= 5).sort((x, y) => ord(y) - ord(x)).slice(0, 4));
  return all.filter(p => p.s && (box(p) || (frac < .3 && p.d.slice(-1).some(d => recent.has(d)))))
    .sort((x, y) => y.m - x.m).slice(0, 10).map(p => {
      const r = {};
      for (const k of KEYS.NBA) r[k] = .6 * mean(p.s[k].slice(-10)) + .4 * mean(p.s[k]);
      return { p, m: p.m, r };
    });
}
function nflDepth(all, box) {
  const last = Math.max(0, ...all.filter(p => p.w).map(p => p.w[p.w.length - 1]));
  const on = p => box(p) || (p.st === 'ACT' && p.s && p.w[p.w.length - 1] >= last - 2);
  const rate = (p, k) => { const x = p.s && p.s[k]; return x ? .5 * mean(x.slice(-5)) + .5 * mean(x) : 0; };
  const qbs = all.filter(p => p.p === 'QB' && (p.st === 'ACT' || box(p)));
  const thr = p => { const b = box(p); return (b ? b.att * 100 : 0) + (p.s ? mean(p.s.att.slice(-3)) + (on(p) ? 20 : 0) : 0); };
  const qb = qbs.sort((x, y) => thr(y) - thr(x))[0];
  const rows = all.filter(p => p !== qb && p.p !== 'QB' && p.s && on(p)).map(p => {
    const r = {};
    for (const k of KEYS.NFL) r[k] = rate(p, k);
    if (!r.tgt) r.tgt = r.rec / .77;                 // backs' targets aren't in the logs
    return { p, r };
  });
  const keep = new Set();
  for (const [k, n] of [['tgt', 7], ['carries', 3], ['tkl', 10], ['sacks', 6]]) rows.slice().sort((x, y) => y.r[k] - x.r[k]).slice(0, n).forEach(x => x.r[k] > 0 && keep.add(x));
  const list = [...keep];
  if (qb) {
    const r = {}; for (const k of KEYS.NFL) r[k] = rate(qb, k);
    // a quarterback with little on record is treated as a typical backup
    if (r.att < 12) Object.assign(r, { att: 32, comp: 20, passyds: 205, passtd: 1.1, int: .9, carries: 3, rushyds: 10 });
    if (!r.carries) r.carries = r.rushyds / 4.6;
    list.unshift({ p: qb, r, qb: true });
  }
  return list;
}

/* ---------- shared helpers ---------- */
const cum = w => { let s = 0; const c = w.map(x => s += Math.max(0, x)); return s > 0 ? c.map(x => x / s) : null; };
const pick = (c, u) => { if (!c) return -1; let i = 0; while (i < c.length - 1 && u > c[i]) i++; return i; };
const other = (c, r, not) => { let i = -1; for (let k = 0; k < 6; k++) { i = pick(c, r()); if (i !== not) return i; } return -1; };
const mk = g => g.teams.map(t => t.players.map(p => p.cur ? p.cur.slice() : new Array(KEYS[g.sp].length).fill(0)));

/* ---------- NBA: possession by possession ---------- */
const TO = .125, OREB = .26, FTSHARE = .17, FT = .78;
function nba(g, seed, scale, log, fresh) {
  const r = rngOf(seed), live = fresh ? null : g.live;
  const box = fresh ? g.teams.map(t => t.players.map(() => [0, 0, 0, 0, 0, 0])) : mk(g);
  const s = live ? live.score.slice() : [0, 0];
  const total = g.mean[0] + g.mean[1];
  // scoring runs hot or cold for both teams together; what has happened so far shifts the guess
  let hot = 0, hotSd = .046;
  if (live) {
    const f = clamp(1 - live.rem / 2880, 0, 1);
    if (f > .02) { const v = .0021, w = v / (v + .0031 / f); hot = w * ((s[0] + s[1]) / (total * f) - 1); hotSd *= Math.sqrt(1 - w); }
  }
  const pace = 1 + clamp(hot + hotSd * gauss(r), -.2, .2);
  const T = g.teams.map((t, i) => {
    const f = t.players.map(() => Math.exp(.17 * gauss(r) - .0145));
    const R = k => t.players.map((p, j) => p.r[k] * f[j]);
    const p3 = R('3pm'), pts = R('pts'), sum = pts.reduce((x, y) => x + y, 0) || 1;
    const t3 = clamp(3 * p3.reduce((x, y) => x + y, 0) / sum, .2, .5);
    const two = pts.map((x, j) => Math.max(.12 * x, x * (1 - FTSHARE) - 3 * p3[j]));
    const mu = g.mean[i] * scale[i] * pace / 95;
    // points per chance, allowing for offensive rebounds keeping a possession alive
    let c = mu, a3 = 0, a2 = 0, af = 0, miss = 0;
    for (let n = 0; n < 4; n++) { a3 = c * t3 / 3; af = c * FTSHARE / (2 * FT); a2 = c * (1 - FTSHARE - t3) / 2; miss = Math.max(.1, 1 - TO - a3 - a2 - af); c = mu * (1 - miss * OREB); }
    return { a3, a2, af, c3: cum(p3), c2: cum(two), cf: cum(pts.map((x, j) => x * (x > 0 ? 1 : 0))), reb: cum(R('reb')), ast: cum(R('ast').map((x, j) => x / (1 - Math.min(.6, 1.15 * pts[j] / sum)))), stl: cum(R('stl')), blk: cum(R('blk')) };
  });
  const luck = [0, 0];                                 // evens out streaks so final margins spread like real ones
  let per = live ? live.per : 1, ot = per > 4, left = live ? (ot ? live.rem : live.rem - (4 - per) * 720) : 720, o = live && live.poss != null ? live.poss : r() < .5 ? 0 : 1;
  const say = (type, team, who, pts, extra) => log && log.push({ per, left, type, team, who, pts, s: s.slice(), box: log.full ? box.map(t => t.map(x => x.slice())) : null, ...extra });
  if (log && !live) say('tip', o, -1, 0);
  for (let guard = 0; guard < 900; guard++) {
    if (left <= 0) {
      if (log) { left = 0; say('end', -1, -1, 0); }
      if (per >= 4 && s[0] !== s[1]) break;
      per++; left = per > 4 ? 300 : 720; if (per > 4) o = r() < .5 ? 0 : 1;
      continue;
    }
    const X = T[o], d = 1 - o, B = box[o];
    let first = true;
    for (let k = 0; k < 6; k++) {
      left -= first ? 3 + (r() + r()) * 11.3 : 2 + r() * 11;
      if (left < 0) { left = 0; break; }
      first = false;
      const adj = 1 - .034 * luck[o], u = r() / adj;
      let got = 0, kept = false;
      if (u < X.a3) {
        const i = pick(X.c3, r()); B[i][0] += 3; B[i][3]++; s[o] += 3; got = 3;
        const as = r() < .80 ? other(X.ast, r, i) : -1; if (as >= 0) B[as][2]++;
        say('three', o, i, 3, { as });
      } else if (u < X.a3 + X.a2) {
        const i = pick(X.c2, r()); B[i][0] += 2; s[o] += 2; got = 2;
        const as = r() < .54 ? other(X.ast, r, i) : -1; if (as >= 0) B[as][2]++;
        say('two', o, i, 2, { as });
      } else if (u < X.a3 + X.a2 + X.af) {
        const i = pick(X.cf, r()); const n = (r() < FT ? 1 : 0) + (r() < FT ? 1 : 0); B[i][0] += n; s[o] += n; got = n;
        if (n < 2 && r() < .5) { const j = pick(T[d].reb, r()); box[d][j][1]++; }
        say('ft', o, i, n);
      } else if (u < X.a3 + X.a2 + X.af + TO) {
        const st = r() < .58 ? pick(T[d].stl, r()) : -1; if (st >= 0) box[d][st][4]++;
        const i = pick(X.c2, r()); say('to', o, i, 0, { st });
      } else {
        const i = pick(r() < .5 ? X.c3 : X.c2, r()), bl = r() < .125 ? pick(T[d].blk, r()) : -1; if (bl >= 0) box[d][bl][5]++;
        kept = r() < OREB;
        const w = kept ? o : d, j = pick(T[w].reb, r()); box[w][j][1]++;
        say(bl >= 0 ? 'block' : 'miss', o, i, 0, { bl, rb: j, off: kept });
      }
      luck[o] = .9 * (luck[o] + got - (X.a3 * 3 + X.a2 * 2 + X.af * 1.56));
      if (!kept) break;
    }
    o = 1 - o;
  }
  return { s, box };
}

/* ---------- NFL: play by play ---------- */
function nfl(g, seed, scale, log, fresh) {
  const r = rngOf(seed), live = fresh ? null : g.live;
  const box = fresh ? g.teams.map(t => t.players.map(() => new Array(13).fill(0))) : mk(g);
  const s = live ? live.score.slice() : [0, 0], shared = .05 * gauss(r);
  const T = g.teams.map((t, i) => {
    const P = t.players, f = P.map(() => Math.exp(.22 * gauss(r) - .024));
    const q = P[0] && P[0].qb ? P[0] : null, sum = k => P.reduce((x, p) => x + p.r[k], 0);
    const car = P.map((p, j) => p.r.carries * f[j]), tg = P.map((p, j) => p === q ? 0 : p.r.tgt * f[j]);
    const rec = sum('rec') || 1, ypr = sum('recyds') / rec || 10.8, cr = clamp(rec / (sum('tgt') || 1), .5, .8);
    const e = scale[i] * Math.exp(shared + .04 * gauss(r));
    return {
      e, q: q ? 0 : -1, pass: clamp((q ? q.r.att : 33) / ((q ? q.r.att : 33) + sum('carries') || 1), .45, .68),
      comp: clamp(q ? q.r.comp / q.r.att : .64, .55, .72), int: clamp(q ? q.r.int / q.r.att : .023, .012, .04),
      run: cum(car), tgt: cum(tg),                    // a few touches go to players off the depth chart
      tkl: cum(P.map((p, j) => p.r.tkl * f[j])), sack: cum(P.map((p, j) => p.r.sacks * f[j])),
      cr: P.map(p => clamp((p.r.tgt ? p.r.rec / p.r.tgt : cr) / cr, .75, 1.2)), yr: P.map(p => clamp((p.r.rec > .5 ? p.r.recyds / p.r.rec : ypr) / ypr, .6, 1.6)),
      yc: P.map(p => clamp(p.r.carries > 1 ? p.r.rushyds / p.r.carries / 4.3 : 1, .75, 1.35)),
    };
  });
  let per = live ? live.per : 1, left = live ? (per > 4 ? live.rem : live.rem - (4 - per) * 900) : 900;
  let o = live && live.poss != null ? live.poss : r() < .5 ? 0 : 1, yl = 70, down = 1, togo = 10;
  let second = 1 - o, otHad = [false, false], done = false;
  if (live && live.yl != null && live.down) { yl = clamp(live.yl, 1, 99); down = live.down; togo = Math.min(live.togo || 10, yl); }
  const spot = () => yl > 50 ? [o, 100 - yl] : [1 - o, yl];
  const say = (type, team, who, x) => log && log.push({ per, left: Math.max(0, left), type, team, who, s: s.slice(), box: log.full ? box.map(t => t.map(y => y.slice())) : null, ...x });
  const start = y => { yl = y; down = 1; togo = Math.min(10, yl); };
  const flip = y => { if (per > 4) { otHad[o] = true; if (otHad[0] && otHad[1] && s[0] !== s[1]) done = true; } o = 1 - o; start(clamp(y, 1, 99)); };
  const kick = to => { flip(70 - Math.round(gauss(r) * 5 - 2)); say('kick', 1 - o, -1, { yl, o }); };
  if (log && !live) say('kick', 1 - o, -1, { yl, o });
  const tackle = () => { const D = T[1 - o]; if (!D.tkl) return -1; const i = pick(D.tkl, r()); box[1 - o][i][11]++; if (r() < .22) { const j = other(D.tkl, r, i); if (j >= 0) box[1 - o][j][11]++; } return i; };
  const score6 = () => {
    s[o] += 6; const late = per >= 4 && left < 600, df = s[o] - s[1 - o];
    if (late && [-2, -5, -10, 1, 4].includes(df)) { const ok = r() < .48; if (ok) s[o] += 2; return ok ? 'Two-point try is good' : 'Two-point try fails'; }
    const ok = r() < .945; if (ok) s[o] += 1; return ok ? 'Extra point is good' : 'Extra point is no good';
  };
  for (let guard = 0; guard < 420 && !done; guard++) {
    if (left <= 0) {
      say('end', -1, -1, { yl, o });
      if (per === 2) { per = 3; left = 900; o = second; start(70); say('kick', 1 - o, -1, { yl, o }); continue; }
      if (per >= 4 && (s[0] !== s[1] || per > 4)) break;
      if (per === 4) { per = 5; left = 600; o = r() < .5 ? 0 : 1; start(70); say('kick', 1 - o, -1, { yl, o }); continue; }
      per++; left = 900; continue;
    }
    const X = T[o], B = box[o], df = s[o] - s[1 - o], q4 = per >= 4;
    const hurry = (q4 && df < 0 && left < 300) || (per === 2 && left < 110), milk = q4 && df > 0 && left < 360;
    const run0 = hurry ? 14 + r() * 8 : milk ? 40 + r() * 4 : 30 + r() * 12;
    const at = { yl, down, togo, o };
    if (down === 4) {
      const must = q4 && df < 0 && (left < 150 || (left < 420 && df < -8)), fgd = yl + 17;
      const go = must ? !(df >= -3 && fgd <= 55) : togo <= 1 ? (yl < 60 && r() < .55) : togo <= 3 && yl < 45 && yl > 33 ? r() < .45 : false;
      if (!go) {
        if (fgd <= 58) {
          const ok = r() < clamp(1.18 - .0085 * Math.max(fgd, 22) - Math.max(0, fgd - 50) * .012, .35, .985); left -= 5;
          if (ok) { s[o] += 3; say('fg', o, -1, { ...at, d: fgd }); kick(); }
          else { say('fgmiss', o, -1, { ...at, d: fgd }); const y = yl; flip(100 - y - 7); }
          continue;
        }
        const net = clamp(42 + gauss(r) * 8, 20, 62), to = yl - net; left -= 9;
        say('punt', o, -1, { ...at, d: Math.round(net) }); flip(to < 5 ? 80 : 100 - to); continue;
      }
    }
    let pp = X.pass - .03 + (down === 3 ? (togo > 5 ? .28 : togo <= 2 ? -.12 : .15) : down === 2 && togo > 7 ? .08 : 0) + (yl < 6 ? -.12 : 0) + (hurry ? .28 : milk ? -.33 : 0) + (q4 && df < -8 ? .12 : 0);
    let gain = 0, stop = false, turn = null, ev;
    if (r() < clamp(pp, .08, .97)) {
      const u = r();
      if (u < .066) {
        gain = -Math.round(4 + r() * 6); const D = T[1 - o], i = pick(D.sack, r()); if (i >= 0) { box[1 - o][i][12]++; box[1 - o][i][11]++; }
        ev = ['sack', X.q, { by: i }];
      } else {
        const i = r() < .07 ? -1 : pick(X.tgt, r()); if (X.q >= 0) B[X.q][3]++;
        if (r() < X.int / Math.sqrt(X.e)) { if (X.q >= 0) B[X.q][4]++; turn = Math.round(r() * 14); ev = ['int', X.q, { to: i }]; }
        else {
          if (i >= 0) B[i][9]++;
          if (r() < clamp(X.comp * (i >= 0 ? X.cr[i] : 1) * Math.pow(X.e, .45) * (yl < 12 ? .88 : 1), .35, .86)) {
            const y = -Math.log(1 - r() * .985) * 7.1 - Math.log(1 - r() * .985) * 3.9;
            gain = Math.min(yl, Math.max(-3, Math.round(y * (i >= 0 ? X.yr[i] : 1) * X.e - .4)));
            if (X.q >= 0) { B[X.q][2]++; B[X.q][0] += gain; } if (i >= 0) { B[i][7]++; B[i][8] += gain; }
            if (gain < yl) tackle();
            ev = ['pass', X.q, { to: i }];
          } else { stop = true; ev = ['inc', X.q, { to: i }]; }
        }
      }
    } else {
      const i = r() < .05 ? -1 : pick(X.run, r()), u = r();
      const y = u < .2 ? -2.2 * r() : u < .96 ? .8 - Math.log(1 - r() * .98) * 3.7 : 12 + r() * 32;
      gain = Math.min(yl, Math.round(y * (i >= 0 ? X.yc[i] : 1) * X.e));
      if (i >= 0) { B[i][6]++; B[i][5] += gain; }
      if (gain < yl) tackle();
      if (r() < .009) turn = 0;
      ev = [turn === 0 ? 'fumble' : 'run', i, {}];
    }
    left -= stop ? 6 : turn != null ? 10 : (hurry && r() < .4 ? 7 : run0);
    if (turn != null) { const y = yl - gain; say(ev[0], o, ev[1], { ...at, ...ev[2], gain }); flip(100 - y + (ev[0] === 'int' ? 12 - turn : 0)); continue; }
    if (gain >= yl) {
      if (ev[0] === 'pass') { if (X.q >= 0) B[X.q][1]++; if (ev[2].to >= 0) B[ev[2].to][10]++; } else if (ev[1] >= 0) B[ev[1]][10]++;
      const xp = score6(); say(ev[0], o, ev[1], { ...at, ...ev[2], gain, td: true, xp });
      if (per > 4 && otHad[1 - o]) break;
      kick(); continue;
    }
    yl -= gain;
    if (yl >= 100) { s[1 - o] += 2; say('safety', 1 - o, -1, { ...at, gain }); flip(60); continue; }
    togo -= gain;
    if (togo <= 0) { down = 1; togo = Math.min(10, yl); }
    else down++;
    say(ev[0], o, ev[1], { ...at, ...ev[2], gain, fd: down === 1 });
    if (down > 4) { say('downs', o, -1, { yl, o }); flip(100 - yl); }
  }
  return { s, box };
}

const play = (g, seed, scale, log, fresh) => (g.sp === 'NBA' ? nba : nfl)(g, seed, scale, log, fresh);
/* tune each offense so full games average the projected score */
function calibrate(g) {
  const sc = [1, 1], n = g.sp === 'NBA' ? 1500 : 800, pw = g.sp === 'NBA' ? 1 : .5;
  for (let k = 0; k < (g.sp === 'NBA' ? 2 : 5); k++) {
    let a = 0, h = 0;
    for (let i = 0; i < n; i++) { const x = play(g, 9e6 + i, sc, null, true).s; a += x[0]; h += x[1]; }
    sc[0] = clamp(sc[0] * Math.pow(g.mean[0] / (a / n), pw), .4, 2.2); sc[1] = clamp(sc[1] * Math.pow(g.mean[1] / (h / n), pw), .4, 2.2);
  }
  return sc;
}
/* n runs; tick(done, summary) lets the caller show progress */
function* runner(g, n, step = 500) {
  const sc = g.scale || (g.scale = calibrate(g)), K = KEYS[g.sp].length, cap = 700;
  const hist = g.teams.map(t => t.players.map(() => Array.from({ length: K }, () => ({}))));
  const C = COMBO[g.sp], ck = Object.keys(C), ci = ck.map(k => C[k].map(x => KEYS[g.sp].indexOf(x)));
  const combos = g.teams.map(t => t.players.map(() => ck.map(() => ({}))));
  const A = new Int16Array(n), H = new Int16Array(n);
  for (let i = 0; i < n; i++) {
    const x = play(g, i + 1, sc); A[i] = x.s[0]; H[i] = x.s[1];
    x.box.forEach((t, ti) => t.forEach((p, pi) => {
      const hp = hist[ti][pi]; for (let k = 0; k < K; k++) hp[k][p[k]] = (hp[k][p[k]] || 0) + 1;
      const cp = combos[ti][pi]; ci.forEach((ix, c) => { let v = 0; for (const j of ix) v += p[j]; cp[c][v] = (cp[c][v] || 0) + 1; });
    }));
    if ((i + 1) % step === 0 && i + 1 < n) yield { done: i + 1 };
  }
  const players = g.teams.map((t, ti) => t.players.map((p, pi) => {
    const d = {}; KEYS[g.sp].forEach((k, j) => d[k] = hist[ti][pi][j]); ck.forEach((k, j) => d[k] = combos[ti][pi][j]);
    return { key: p.key, id: p.id, n: p.n, pos: p.pos, qb: !!p.qb, d };
  }));
  return { n, a: Array.from(A), h: Array.from(H), players, scale: sc };
}
function run(g, n) { const it = runner(g, n); let x; do x = it.next(); while (!x.done); return x.value; }
/* chance a stat finishes over a line; pushes are left out */
function over(dist, line) { let o = 0, u = 0; for (const [v, c] of Object.entries(dist)) if (+v > line) o += c; else if (+v < line) u += c; return o + u ? o / (o + u) : .5; }
const avg = dist => { let s = 0, n = 0; for (const [v, c] of Object.entries(dist)) { s += v * c; n += c; } return n ? s / n : 0; };
/* home win chance partway through a game */
function winProb(g, sc, per, left, ev) {
  const N = g.sp === 'NBA', q = N ? 720 : 900, rem = Math.max(0, per > 4 ? left : left + (4 - per) * q), lead = sc[1] - sc[0];
  if (rem <= 0) return lead > 0 ? 1 : lead < 0 ? 0 : .5;
  const f = rem / REG[g.sp]; let e = lead + (g.mean[1] - g.mean[0]) * f;
  if (!N && ev && ev.o != null && ev.yl != null) e += (ev.o === 1 ? 1 : -1) * Math.max(-.5, 5.6 - ev.yl * .062) * Math.min(1, rem / 240 + .3);
  return clamp(Phi(e / (SD[g.sp] * Math.sqrt(f) + .3)), .002, .998);
}
/* replay one run as a list of events, each with the running box score and win chance */
function replay(g, i) {
  const log = []; log.full = true;
  const x = play(g, i + 1, g.scale || (g.scale = calibrate(g)), log);
  for (const e of log) e.wp = winProb(g, e.s, e.per, e.left, e.td || e.type === 'fg' ? null : e);
  const z = log[log.length - 1]; if (z) z.wp = x.s[1] > x.s[0] ? 1 : x.s[1] < x.s[0] ? 0 : .5;
  return { i, s: x.s, log };
}
const SIM = { build, run, runner, replay, over, avg, winProb, KEYS, COMBO, SD, nameKey };
if (typeof module !== 'undefined' && module.exports) module.exports = SIM;
root.SIM = SIM;
/* as a Web Worker: {id, g, n} in; progress and the result out */
if (typeof WorkerGlobalScope !== 'undefined' && root instanceof WorkerGlobalScope) root.onmessage = m => {
  const { id, g, n } = m.data, it = runner(g, n); let x;
  while (!(x = it.next()).done) root.postMessage({ id, done: x.value.done });
  root.postMessage({ id, done: n, res: x.value });
};
})(typeof self !== 'undefined' ? self : globalThis);
