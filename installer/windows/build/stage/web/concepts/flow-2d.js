// Proteox 3CL gas schematic (2D). Layout: flow-layout.js (manual Fig. 48, landscape).
// Flat Swiss style in the dashboard's design system: line weight/colour = pressure side, moving dots =
// gas flowing now, readings as big numbers above the line coloured by their limit grade, device names on hover.
// Text scales up when the drawing is shown small. Read-only.
import { url, si, siParts, gradeColor, textInk, streamOf, DESC, MV_NORMAL, PRESETS as PRE, makeState, flowCalc, sideInfo, buildModeButtons, markMode, MODES, setDigits, labelLive, turboHz, tankFull, guideState, watchHost, expandHost, selKeys, keyToSel, selectInHost } from './flow-common.js';
import { VIEW, PATH, LINE, lineClass, HOPS, VALVES, TWO_WAY, REVERSE, PUMPS, GAUGES, RELIEF, SWITCHES, DR, TANK, ZONE, TRAP, SP3, OVC, CALLOUTS, dirAt, junctions } from './flow-layout.js';

const $ = id => document.getElementById(id);
const Q = new URLSearchParams(location.search), EMBED = Q.has('embed');
if (Q.get('theme')) document.documentElement.setAttribute('data-theme', Q.get('theme'));
if (EMBED) document.documentElement.classList.add('embed');
const DARK = () => document.documentElement.getAttribute('data-theme') === 'dark';
const svg = $('map');
let model = null, L = null, mode = 'live';
// inside the dashboard: follow its settings (significant digits) and its panel state (collapsed = glance view)
let host = { embedded: false, expanded: true, prefs: {}, sel: null };
// what to draw: a guide step chosen in the dashboard, a procedure preview, or the live circuit
const stateNow = () => host.guide && mode === 'live' ? guideState(model, L, host.guide) : makeState(model, L, mode);
const collapsed = () => host.embedded && !host.expanded;

// ---- helpers ---------------------------------------------------------------------------------
const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;');
const D = pts => 'M' + pts.map(p => p[0] + ',' + p[1]).join(' L');
const hx = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
const mix = (a, b, t) => '#' + hx(a).map((x, i) => Math.round(x + (hx(b)[i] - x) * t).toString(16).padStart(2, '0')).join('');
const R = 1.5;   // corner radius for every shape
// path that bridges over the listed crossing points; returns [full path, bridge arcs only]
function hopped(pts, hops) {
  if (!hops) return [D(pts), ''];
  let s = 'M' + pts[0][0] + ',' + pts[0][1], arcs = '';
  for (let i = 1; i < pts.length; i++) {
    const [x0, y0] = pts[i - 1], [x1, y1] = pts[i], r = 10;
    hops.filter(([hx, hy]) => (y0 === y1 && hy === y0 && hx > Math.min(x0, x1) && hx < Math.max(x0, x1)) || (x0 === x1 && hx === x0 && hy > Math.min(y0, y1) && hy < Math.max(y0, y1)))
      .forEach(([hx, hy]) => {
        let a, start;
        if (y0 === y1) { const dx = Math.sign(x1 - x0) * r; start = (hx - dx) + ',' + hy; a = ' A' + r + ',' + r + ' 0 0 ' + (dx > 0 ? 1 : 0) + ' ' + (hx + dx) + ',' + hy; }
        else { const dy = Math.sign(y1 - y0) * r; start = hx + ',' + (hy - dy); a = ' A' + r + ',' + r + ' 0 0 ' + (dy > 0 ? 0 : 1) + ' ' + hx + ',' + (hy + dy); }
        s += ' L' + start + a; arcs += ' M' + start + a;
      });
    s += ' L' + x1 + ',' + y1;
  }
  return [s, arcs];
}
function arrows(pts) {   // chevrons at the middle of each long segment, pointing along the flow
  let s = '';
  for (let i = 1; i < pts.length; i++) {
    const [x0, y0] = pts[i - 1], [x1, y1] = pts[i]; if (Math.hypot(x1 - x0, y1 - y0) < 64) continue;
    s += '<path d="M-3.5,-4 L2.5,0 L-3.5,4" transform="translate(' + ((x0 + x1) / 2) + ',' + ((y0 + y1) / 2) + ') rotate(' + (Math.atan2(y1 - y0, x1 - x0) * 180 / Math.PI).toFixed(0) + ')" class="arrow"/>';
  }
  return s;
}
const txt = (x, y, t, a = 'start', cls = 't-tag') => '<text x="' + x + '" y="' + y + '" text-anchor="' + a + '" class="' + cls + '">' + esc(t) + '</text>';
const box = (x, y, w, h, cls, extra = '') => '<rect x="' + x + '" y="' + y + '" width="' + w + '" height="' + h + '" rx="' + R + '" class="' + cls + '"' + extra + '/>';
// scale group: grows with --s (or --sd inside vessels) around its anchor so small panels stay readable
const sc = (x, y, inner, v = 's') => '<g class="sc' + (v === 'sd' ? ' sd' : '') + '" style="transform-origin:' + x + 'px ' + y + 'px">' + inner + '</g>';
// big number + small unit, number in the limit-grade colour; shrinks to fit maxW when many digits are shown
function num(x, y, r, unit, size, anchor = 'start', maxW = 0) {
  const [n, u] = siParts(r && r.value, unit), col = textInk(gradeColor(r, L), DARK());
  if (maxW) { const w = n.length * size * 0.6 + u.length * size * 0.32 + 4; if (w > maxW) size = Math.max(12, Math.floor(size * maxW / w)); }
  return '<text x="' + x + '" y="' + y + '" text-anchor="' + anchor + '" class="t-val" style="font-size:' + size + 'px"><tspan' + (col ? ' style="fill:' + col + '"' : '') + '>' + esc(n) +
    '</tspan><tspan dx="' + (size * 0.14).toFixed(1) + '" class="t-unit" style="font-size:' + Math.max(11, Math.round(size * 0.5)) + 'px">' + esc(u) + '</tspan></text>';
}
// gauge on the line: a graded square on the pipe, a hairline leader and the reading beside it
function gauge(id, x, y, lab, side, align, r) {
  const col = gradeColor(r, L) || 'var(--sheet)';
  let g;
  if (side === 'n') {
    const tx = align === 'end' ? x - 7 : x + 7, a = align === 'end' ? 'end' : 'start';
    g = sc(x, y - 7, '<path d="M' + x + ',' + (y - 7) + ' L' + x + ',' + (y - 47) + '" class="glead"/>' + txt(tx, y - 38, lab, a, 't-tag gtag') + num(tx, y - 14, r, 'Pa', 22, a));
  } else {
    const sg = side === 'w' ? -1 : 1, tx = x + sg * 17, a = side === 'w' ? 'end' : 'start';
    g = sc(x + sg * 7, y, '<path d="M' + (x + sg * 7) + ',' + y + ' L' + (x + sg * 13) + ',' + y + '" class="glead"/>' + txt(tx, y - 9, lab, a, 't-tag gtag') + num(tx, y + 15, r, 'Pa', 22, a));
  }
  return '<g class="hot gauge" data-key="' + id + '">' + g + box(x - 5.5, y - 5.5, 11, 11, 'gmark', ' style="fill:' + col + '"') + '</g>';
}
const valveGlyph = (two, ang, open) => '<g transform="rotate(' + ang + ')">' + (two
  ? '<path d="M-7,-5.5 L0,0 L-7,5.5 Z M7,-5.5 L0,0 L7,5.5 Z" class="vg' + (open ? ' on' : '') + '"/>'
  : '<path d="M-6,-5.5 L3.5,0 L-6,5.5 Z" class="vg' + (open ? ' on' : '') + '"/><line x1="5.5" y1="-6" x2="5.5" y2="6" class="vseat"/>') + '</g>';
function valveSvg(id, x, y, open, kind, ang, two) {
  const handle = kind === 'MV' ? '<path d="M0,-12 L0,-18 M-6,-18 L6,-18" class="vhandle"/>' : '';
  const spring = kind === 'RV' ? '<path d="M0,-12 L-3,-15 L3,-18 L-3,-21 L3,-24" class="vspring"/>' : '';
  return '<g class="hot valve ' + (kind === 'RV' ? 'rv' : open ? 'open' : 'shut') + '" data-key="' + id + '" transform="translate(' + x + ',' + y + ')">' + handle + spring +
    box(-12, -12, 24, 24, 'vbody') + valveGlyph(two, ang, open && kind !== 'RV') + '</g>';
}
function pumpSvg(id, on, hz) {
  const [x, y, kind] = PUMPS[id];
  let g = '';
  if (kind === 'turbo') for (let i = 0; i < 6; i++) g += '<path d="M0,0 L' + (Math.cos(i * 1.047) * 11).toFixed(1) + ',' + (Math.sin(i * 1.047) * 11).toFixed(1) + '" class="pg"/>';
  else if (kind === 'scroll') g = '<path d="M0,0 C4,-1 5,5 0,6 C-6,7 -8,-2 -3,-7 C3,-12 12,-6 11,2" class="pg"/>';
  // compressor: four chevrons pressing in on the gas at the centre (symmetric, so it reads the same at any phase)
  else g = '<path d="M-5,-12 L0,-7 L5,-12 M-5,12 L0,7 L5,12 M-12,-5 L-7,0 L-12,5 M12,-5 L7,0 L12,5" class="pg" style="stroke-linejoin:round"/>';
  const below = y > 400, ty = y + (below ? 40 : -30), comp = kind === 'comp';
  const body = comp ? '<g class="' + (on ? 'squeeze' : '') + '">' + g + '</g><g class="' + (on ? 'squeeze-core' : '') + '"><circle r="3" class="pgdot"/></g>' : '<g class="' + (on ? 'spin' : '') + '">' + g + '</g>';
  return '<g class="hot pump' + (on ? ' on' : '') + '" data-key="' + id + '" transform="translate(' + x + ',' + y + ')">' + box(-20, -20, 40, 40, 'pbody') + body + '</g>' +
    sc(x, ty - 4, txt(x, ty, id, 'middle')) + (hz == null ? '' : sc(x, y + 34, txt(x, y + 38, si(hz, 'Hz'), 'middle', 't-tag')));
}
// temperature trend (last 2 h) under a reading: hairline in ink, the current point in the limit colour.
// Log scale when the window spans a decade or more (cool-down), otherwise linear with a 2 % minimum span so noise stays flat.
const TREND_CH = ['DRI-PT1-S', 'DRI-PT2-S', 'DRI-STL-S', 'DRI-CLD-S', 'DRI-MIX-S'], trend = {};
const bucket = (v, n) => { if (v.length <= n) return v; const o = []; for (let i = 0; i < n; i++) { const a = Math.floor(i * v.length / n), b = Math.max(a + 1, Math.floor((i + 1) * v.length / n)); let t = 0; for (let j = a; j < b; j++) t += v[j]; o.push(t / (b - a)); } return o; };
function spark(x, y, w, h, ch, r) {
  const v = (trend[ch] || []).slice(); if (r && typeof r.value === 'number' && isFinite(r.value)) v.push(r.value);
  if (v.length < 2) return '';
  const lg = v.every(a => a > 0) && Math.max(...v) / Math.min(...v) >= 10, f = lg ? Math.log10 : a => a, q = v.map(f);
  let lo = Math.min(...q), hi = Math.max(...q); const mid = (lo + hi) / 2, minSpan = lg ? 0.1 : Math.abs(mid) * 0.02 || 1e-12;
  if (hi - lo < minSpan) { lo = mid - minSpan / 2; hi = mid + minSpan / 2; }
  const pts = q.map((a, i) => [(x + i * w / (q.length - 1)).toFixed(1), (y + h - (a - lo) / (hi - lo) * h).toFixed(1)]), e = pts[pts.length - 1];
  return '<path d="M' + x + ',' + (y + h) + ' L' + (x + w) + ',' + (y + h) + '" class="sbase"/><path d="' + D(pts) + '" class="spark"/>' +
    '<rect x="' + (e[0] - 2.75) + '" y="' + (e[1] - 2.75) + '" width="5.5" height="5.5" rx="1" class="sdot" style="fill:' + (gradeColor(r, L) || 'var(--ink-1)') + '"/>';
}
async function loadTrends() {
  const end = Date.now(), start = end - 2 * 3600e3;   // the gateway's fixed ranges have no 2 h, so ask for the window
  await Promise.all(TREND_CH.map(async ch => {
    try {
      const j = await (await fetch(url('/api/history?channel=' + encodeURIComponent(ch) + '&start_ms=' + start + '&end_ms=' + end), { cache: 'no-store' })).json();
      trend[ch] = bucket((j.points || []).map(p => p[1]).filter(a => typeof a === 'number' && isFinite(a)), 60);
    } catch (e) { /* no history: no trend line */ }
  }));
  render();
}
const portSvg = (x, y) => '<g class="port" transform="translate(' + x + ',' + y + ')"><rect x="0" y="-11" width="4" height="22" rx="1"/><rect x="7" y="-11" width="4" height="22" rx="1"/></g>';

// ---- render --------------------------------------------------------------------------------
function render() {
  if (!model || !L) return;
  const dark = DARK(), sheet = dark ? '#11161D' : '#FFFFFF';
  const st = stateNow(), { res, rawOpen } = flowCalc(model, st), used = new Set(), T = L.temperatures || {}, P = L.pressures || {};
  // idle lines: light theme fades toward the sheet; dark theme fades toward light grey so closed runs stay visible
  const idle = (base, open) => dark ? mix(base, open ? '#8D99A5' : '#4E5A66', open ? 0.5 : 0.8) : mix(base, sheet, open ? 0.45 : 0.72);
  const delay = '-' + ((performance.now() / 1000) % 1).toFixed(2) + 's', preview = mode !== 'live';
  // fields: mixture storage, service panel
  let s = box(ZONE.x, ZONE.y, ZONE.w, ZONE.h, 'zone') + sc(ZONE.x + 14, ZONE.y + 16, txt(ZONE.x + 14, ZONE.y + 21, 'MIXTURE STORAGE', 'start', 't-tag minor'));
  s += box(SP3.x, SP3.y, SP3.w, SP3.h, 'zone') + sc(SP3.x + 14, SP3.y + 16, txt(SP3.x + 14, SP3.y + 21, 'SERVICE PANEL 3SP', 'start', 't-tag minor'));
  // pipes: solid tints (no transparency), lines meet at junctions; true crossings bridge over with a gap
  const rank = id => ['high', 'low', 'svc', 'jmp'].indexOf(lineClass(id));
  const order = model.edges.filter(e => PATH[e.id]).sort((a, b) => rank(a.id) - rank(b.id));
  let pipes = '', over = '', bridges = '', flows = '';
  order.forEach(e => {
    const pts = PATH[e.id], cls = lineClass(e.id), dir = res[e.id], open = rawOpen.has(e.id);
    const [base, w] = cls === 'jmp' && dir ? LINE.low : LINE[cls], col = dir ? base : idle(base, open);
    const [d, arcs] = hopped(pts, HOPS[e.id]), dash = cls === 'jmp' && !dir ? ' stroke-dasharray="5 5"' : '';
    const p = '<path d="' + d + '" class="pipe" stroke="' + col + '" stroke-width="' + w + '"' + dash + '/>';
    if (arcs) { bridges += '<path d="' + arcs + '" class="bridge" stroke-width="' + (w + 8) + '"/>'; over += p; } else pipes += p;
    if (dir) { used.add(streamOf(e.id, dir)); const fp = dir > 0 ? pts : pts.slice().reverse(); if (host.prefs.pipeFlow !== false) flows += '<path d="' + D(fp) + '" class="run" style="animation-delay:' + delay + '"/>' + arrows(fp); }
  });
  s += pipes + bridges + over + junctions().map(([x, y]) => '<circle cx="' + x + '" cy="' + y + '" r="3.6" class="junction"/>').join('') + flows;

  // ---- dilution unit: a tall box; stage plates as rules, temperatures sized by importance (MXC largest)
  const dx = DR.x, dy = DR.y, f = L.fridge || {};
  s += '<g class="hot" data-key="DR">' + box(dx - 8, dy - 10, DR.w + 16, 10, 'flange') + box(dx, dy, DR.w, DR.h, 'vessel') +
    [DR.still, DR.cond].map(([x, y]) => box(x - 2, y - 9, 6, 18, 'stub')).join('') +
    sc(dx + 12, dy + 18, txt(dx + 12, dy + 24, 'DILUTION UNIT') + txt(dx + 12, dy + 40, f.major || '—', 'start', 't-sub'), 'sd');
  const rows = [['PT1 PLATE', 'DRI-PT1-S', 20], ['PT2 PLATE', 'DRI-PT2-S', 20], ['STILL', 'DRI-STL-S', 20], ['COLD PLATE', 'DRI-CLD-S', 20], ['MIXING CHAMBER', 'DRI-MIX-S', 30]];
  // the mixing chamber row is a quarter taller; each row: plate rule, stage name, reading, 2 h trend
  const wts = [1, 1, 1, 1, 1.25], unitH = (DR.h - 56) / wts.reduce((a, b) => a + b, 0), sw = DR.w - 50;
  let top = dy + 56;
  rows.forEach(([n, id, size], i) => {
    const big = size > 20;
    s += '<g data-t="' + id + '">' + box(dx + 8, top, DR.w - 16, 2.5, 'plate') + '<rect x="' + (dx + 4) + '" y="' + top + '" width="' + (DR.w - 8) + '" height="' + (wts[i] * unitH).toFixed(1) + '" class="hitrow"/>' +
      sc(dx + 12, top + 10, txt(dx + 12, top + 22, n, 'start', 't-tag' + (big ? '' : ' small')) +
      num(dx + 12, top + (big ? 64 : 52), T[id], 'K', size, 'start', DR.w - 30) + spark(dx + 12, top + (big ? 76 : 61), sw, big ? 22 : 20, id, T[id]), 'sd') + '</g>';
    top += wts[i] * unitH;
  });
  s += '</g>';
  // ---- OVC pump-out (vacuum)
  const ovOpen = !!st.ovcOpen;
  s += '<path d="' + D(OVC.path) + '" class="pipe" stroke="' + (ovOpen ? LINE.svc[0] : idle(LINE.svc[0], true)) + '" stroke-width="' + LINE.svc[1] + '"/>' + portSvg(OVC.port[0], OVC.port[1]) +
    sc(OVC.port[0] + 20, OVC.port[1], txt(OVC.port[0] + 20, OVC.port[1] + 4, 'OVC-VP-01', 'start', 't-tag minor'));
  s += valveSvg('OVC-AV-01', OVC.valve[0], OVC.valve[1], ovOpen, 'AV', 0, false);
  s += gauge('OVC-PG-01', OVC.gauge[0], OVC.gauge[1], 'OVC', 'e', 'start', P['OVC-PG-01']);
  // ---- mixture tank GT-01: flat horizontal vessel on two saddles; filled with gas in proportion to PG-01 / 84 kPa (full tank = full fill)
  const tr = P['3CL-PG-01'], tp = (tr || {}).value, inv = typeof tp === 'number' && tp > 0 ? Math.min(1, tp / tankFull(L)) : 0, fh = (TANK.h - 4) * inv;
  const gas = mix(LINE.low[0], sheet, dark ? 0.55 : 0.7), fy = (TANK.y + TANK.h - 2 - fh).toFixed(1);
  s += '<g class="hot" data-key="GT-01">' + box(TANK.x + 22, TANK.y + TANK.h - 2, 20, 10, 'saddle') + box(TANK.x + TANK.w - 42, TANK.y + TANK.h - 2, 20, 10, 'saddle') +
    box(TANK.x, TANK.y, TANK.w, TANK.h, 'vessel') + (fh > 0.5 ? '<rect x="' + (TANK.x + 2) + '" y="' + fy + '" width="' + (TANK.w - 4) + '" height="' + fh.toFixed(1) + '" rx="1" style="fill:' + gas + '"/>' +
      (inv < 0.97 ? '<path d="M' + (TANK.x + 2) + ',' + fy + ' L' + (TANK.x + TANK.w - 2) + ',' + fy + '" class="gasline" style="stroke:' + LINE.low[0] + '"/>' : '') : '') +
    '<path d="M' + (TANK.x + 14) + ',' + TANK.y + ' L' + (TANK.x + 14) + ',' + (TANK.y + TANK.h) + ' M' + (TANK.x + TANK.w - 14) + ',' + TANK.y + ' L' + (TANK.x + TANK.w - 14) + ',' + (TANK.y + TANK.h) + '" class="seam"/>' +
    sc(TANK.x + 26, TANK.y + 14, txt(TANK.x + 26, TANK.y + 20, 'GT-01 · PG-01') + num(TANK.x + 26, TANK.y + 49, tr, 'Pa', 26) + txt(TANK.x + 26, TANK.y + 66, (inv * 100).toFixed(0) + ' % of ' + si(tankFull(L), 'Pa', 0), 'start', 't-sub'), 'sd') + '</g>';
  // ---- LN2 cold trap NT-01: dewar, liquid nitrogen, the coil the line runs through
  const t = TRAP, cy = PATH.nt01[0][1];
  s += '<g class="hot" data-key="NT-01">' + box(t.x, t.y, t.w, t.h, 'vessel') + '<rect x="' + (t.x + 4) + '" y="' + (t.y + 18) + '" width="' + (t.w - 8) + '" height="' + (t.h - 22) + '" rx="1" class="ln2"/>' + box(t.x - 6, t.y - 6, t.w + 12, 8, 'flange') +
    '<path d="M' + (t.x - 2) + ',' + cy + ' L' + (t.x + 8) + ',' + cy + ' L' + (t.x + 14) + ',' + (cy - 10) + ' L' + (t.x + 24) + ',' + (cy + 10) + ' L' + (t.x + 34) + ',' + (cy - 10) + ' L' + (t.x + 44) + ',' + (cy + 10) + ' L' + (t.x + 50) + ',' + cy + ' L' + (t.x + t.w + 2) + ',' + cy + '" class="coil"/></g>';
  s += sc(t.cx, t.y + t.h + 12, txt(t.cx, t.y + t.h + 18, 'NT-01', 'middle') + txt(t.cx, t.y + t.h + 31, 'LN₂ TRAP', 'middle', 't-sub minor'));
  // ---- 3SP service panel line
  const spOpen = !!st.mv['3SP-MV-01'], spFlow = !!res['3sp'] && spOpen;
  s += '<path d="' + D(SP3.path) + '" class="pipe" stroke="' + (spFlow ? LINE.svc[0] : idle(LINE.svc[0], true)) + '" stroke-width="' + LINE.svc[1] + '"/>' + portSvg(SP3.port[0], SP3.port[1]) +
    sc(SP3.port[0] + 6, SP3.port[1] - 26, txt(SP3.port[0] + 6, SP3.port[1] - 20, '3SP-VP-01', 'middle', 't-tag minor'));
  s += valveSvg('3SP-MV-01', SP3.valve[0], SP3.valve[1], spOpen, 'MV', 0, false) + gauge('3SP-PG-01', SP3.gauge[0], SP3.gauge[1], '3SP', 'n', 'start', P['3SP-PG-01']);
  // ---- small parts: relief valves (to atmosphere), pressure-switch interlocks
  Object.entries(RELIEF).forEach(([id, [x, y, ex, ey]]) => { const X = x + ex * 20, Y = y + ey * 20;
    s += '<g class="hot rvalve" data-key="' + id + '"><path d="M' + x + ',' + y + ' L' + X + ',' + Y + '"/>' + box(X - 4.5, Y - 4.5, 9, 9, '') + '</g>'; });
  Object.entries(SWITCHES).forEach(([id, [x, y, ex, ey]]) => { const sw = (L.switches || {})[id] || {}, X = x + ex * 24, Y = y + ey * 24;
    s += '<g class="hot switch' + (sw.alarm ? ' alarm' : '') + '" data-key="' + id + '"><path d="M' + x + ',' + y + ' L' + X + ',' + Y + '"/>' + box(X - 6, Y - 6, 12, 12, '') + '</g>'; });
  // ---- gauges on the line, pumps, valves
  Object.entries(GAUGES).forEach(([id, [x, y, lab, side, align]]) => { s += gauge(id, x, y, lab, side, align, P[id]); });
  Object.keys(PUMPS).forEach(id => { s += pumpSvg(id, !!st.pump[id], mode === 'live' && id === 'TP-01' ? turboHz(L) : null); });
  Object.keys(VALVES).forEach(id => {
    const [edge, x, y, kind] = VALVES[id], two = TWO_WAY.includes(id), open = kind === 'RV' ? false : kind === 'MV' ? !!st.mv[id] : !!st.av[id];
    const [ddx, ddy] = dirAt(PATH[edge], x, y);
    let ang = Math.atan2(ddy, ddx) * 180 / Math.PI + (REVERSE.includes(id) ? 180 : 0);
    if (two && (res[edge] || 0) < 0) ang += 180;
    s += valveSvg(id, x, y, open, kind, ang.toFixed(0), two);
  });
  // ---- call-outs only in procedure previews (teaching)
  if (preview) CALLOUTS.forEach(([e, t, x, y, a]) => { if (res[e]) { const w = t.length * 6.6 + 18, x0 = a === 'middle' ? x - w / 2 : a === 'end' ? x - w : x; s += '<g class="callout">' + box(x0, y - 10, w, 20, '') + '<text x="' + (x0 + w / 2) + '" y="' + (y + 4) + '" text-anchor="middle">' + t + '</text></g>'; } });
  // guide step: what is not yet as the step needs it
  if (host.guide && mode === 'live') host.guide.todo.forEach(t => { const v = VALVES[t.id], p = PUMPS[t.id], at = v ? [v[1], v[2], 17] : p ? [p[0], p[1], 26] : t.id === 'OVC-AV-01' ? [OVC.valve[0], OVC.valve[1], 17] : null; if (!at) return;
    const [x, y, r] = at, w = t.act.length * 6.9 + 14, right = v && Math.abs(dirAt(PATH[v[0]], x, y)[1]) > 0, bx = right ? x + r + 6 : x - w / 2, by = right ? y - 9 : y + r + 5;
    s += '<g class="todo"><rect x="' + (x - r) + '" y="' + (y - r) + '" width="' + 2 * r + '" height="' + 2 * r + '" rx="4"/><rect class="tb" x="' + bx + '" y="' + by + '" width="' + w + '" height="18" rx="3"/><text x="' + (bx + w / 2) + '" y="' + (by + 13) + '" text-anchor="middle">' + esc(t.act) + '</text></g>'; });
  svg.innerHTML = s;
  if (!EMBED) sideInfo($, model, L, mode, st, res, used);
  $('state').textContent = (f.major || '—') + (f.minor ? ' · ' + f.minor : '');
  const b = $('banner'); b.hidden = !preview; if (preview) b.textContent = 'PROCEDURE PREVIEW · NOT LIVE · ' + ((PRE[mode] || {}).ref || '');
  markSel();
}
// the part selected in the dashboard's device list (or clicked here) gets the dashboard's blue selection frame
function markSel() {
  svg.querySelectorAll('.selbox').forEach(n => n.remove());
  const keys = selKeys(host.sel), m = keys.length && svg.getScreenCTM(); if (!m) return;
  const inv = m.inverse();
  for (const k of keys) {
    const el = k.startsWith('T:') ? svg.querySelector('[data-t="' + k.slice(2) + '"]') : svg.querySelector('[data-key="' + k + '"]');
    const r = el && el.getBoundingClientRect(); if (!r || (!r.width && !r.height)) continue;
    const a = new DOMPoint(r.left, r.top).matrixTransform(inv), z = new DOMPoint(r.right, r.bottom).matrixTransform(inv), p = 7;
    const rc = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
    [['x', a.x - p], ['y', a.y - p], ['width', z.x - a.x + 2 * p], ['height', z.y - a.y + 2 * p], ['rx', 2], ['class', 'selbox']].forEach(([n, v]) => rc.setAttribute(n, typeof v === 'number' ? v.toFixed(1) : v));
    svg.appendChild(rc); break;
  }
}

// ---- size: text grows when the drawing is shown small; tiny panels drop the minor labels ----------------
function fit() {
  const r = svg.getBoundingClientRect(); if (!r.width || !r.height) return;
  const k = Math.min(r.width / VIEW.w, r.height / VIEW.h), s = Math.max(1, Math.min(1.5, 0.8 / k));
  svg.style.setProperty('--s', s.toFixed(3)); svg.style.setProperty('--sd', Math.min(s, 1.25).toFixed(3));
  svg.classList.toggle('compact', k < 0.5);
  requestAnimationFrame(markSel);
}
new ResizeObserver(fit).observe(svg);

// ---- tooltips, modes, polling ----------------------------------------------------------------
const tip = $('tip');
svg.addEventListener('mousemove', e => {
  const el = e.target.closest('[data-key]'); if (!el || collapsed()) { tip.hidden = true; return; }
  const k = el.dataset.key, v = (((L || {}).pressures || {})[k] || {}).value, st = model && L ? stateNow() : null;
  let state = '';
  if (st && VALVES[k]) state = VALVES[k][3] === 'RV' ? 'relief, normally closed' : ((VALVES[k][3] === 'MV' ? st.mv[k] : st.av[k]) ? 'open' : 'closed') + (MV_NORMAL[k] ? ' · normally ' + (MV_NORMAL[k] === 'N.O.' ? 'open' : 'closed') : '');
  if (st && k === 'OVC-AV-01') state = st.ovcOpen ? 'open' : 'closed';
  if (st && k === '3SP-MV-01') state = st.mv[k] ? 'open' : 'closed · normally closed';
  if (st && PUMPS[k]) state = (st.pump[k] ? 'running' : 'off') + (k === 'TP-01' && turboHz(L) != null ? ' · ' + si(turboHz(L), 'Hz') : '');
  tip.innerHTML = '<b>' + esc(k) + '</b>' + (state ? ' <span class="m">· ' + state + '</span>' : '') + '<br>' + (k.includes('PG') ? si(v, 'Pa') : esc(DESC[k] || DESC[k.replace('3CL-', '')] || ''));
  tip.hidden = false; tip.style.left = Math.min(innerWidth - 300, e.clientX + 14) + 'px'; tip.style.top = Math.min(innerHeight - 90, e.clientY + 14) + 'px';
});
svg.addEventListener('mouseleave', () => { tip.hidden = true; });
// collapsed in the dashboard: a quiet glance view; a click opens the panel. Open: a click on a part opens the
// dashboard's detail card for it (same as clicking it in the P&ID or the device list); a click elsewhere clears it.
addEventListener('click', () => { if (collapsed()) expandHost(); });
svg.addEventListener('click', e => {
  if (!host.embedded || collapsed()) return;
  const t = e.target.closest('[data-t]'), el = e.target.closest('[data-key]'), s = t ? { kind: 'temp', id: t.dataset.t } : el ? keyToSel(el.dataset.key) : null;
  if (s) selectInHost(s, e); else if (host.sel) selectInHost(null, null, true);
});
watchHost(h => { host = h; document.documentElement.classList.toggle('collapsed', collapsed()); if (collapsed()) tip.hidden = true; setDigits(h.prefs, L); render(); });
function setMode(m) { mode = m; markMode($('modes'), mode); const sl = $('modeSel'); if (sl) sl.value = m; render(); }
buildModeButtons($('modes'), mode, setMode);
const sel = $('modeSel');
if (sel) { MODES.filter(Boolean).forEach(([k, t]) => { const o = document.createElement('option'); o.value = k; o.textContent = t; sel.appendChild(o); }); sel.onchange = () => setMode(sel.value); }
const keep = Q.get('api'); if (keep) $('to3d').href = 'flow-iso.html?api=' + encodeURIComponent(keep);
async function poll() {
  try { L = await (await fetch(url('/api/live'), { cache: 'no-store' })).json(); setDigits(host.prefs, L); labelLive(sel, L); render(); }
  catch (e) { $('state').textContent = 'gateway unreachable'; }
}
svg.setAttribute('viewBox', '0 0 ' + VIEW.w + ' ' + VIEW.h);
fit();
fetch(url('/api/flow-model'), { cache: 'no-store' }).then(r => r.json()).then(m => { model = m; poll(); setInterval(poll, 3000); loadTrends(); setInterval(loadTrends, 60000); })
  .catch(e => { $('state').textContent = 'flow model unavailable: ' + e.message; });
window.__map = { setMode };
