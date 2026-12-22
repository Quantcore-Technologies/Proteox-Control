// Shared by the 2D pressure map and the 3D twin: flow engine, procedure presets, colours, text.
// Topology comes from /api/flow-model (backend/config/flow/proteox-3cl.json, manual Fig. 48:
// Proteox without the NT-01 bypass). Everything here is read-only.

export const API = new URLSearchParams(location.search).get('api') || '';
export const url = p => (API ? API.replace(/\/$/, '') : '') + p;

// Pressure colour ramp (log10 Pa) used for gauges and pressure bands.
export const RAMP = [[-2, '#2D1E6B'], [0, '#2F67B1'], [2, '#1F9E89'], [4, '#9BD63A'], [5.1, '#F2C12E']];
const hx = h => [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16)];
const mix = (a, b, t) => '#' + hx(a).map((x, i) => Math.round(x + (hx(b)[i] - x) * t).toString(16).padStart(2, '0')).join('');
export function pColor(p) {
  if (typeof p !== 'number' || !isFinite(p)) return null;
  const x = Math.log10(Math.max(0.01, p));
  if (x <= RAMP[0][0]) return RAMP[0][1];
  for (let i = 1; i < RAMP.length; i++) if (x <= RAMP[i][0]) return mix(RAMP[i - 1][1], RAMP[i][1], (x - RAMP[i - 1][0]) / (RAMP[i][0] - RAMP[i - 1][0]));
  return RAMP[RAMP.length - 1][1];
}
export const rampCss = () => 'linear-gradient(90deg,' + RAMP.map(([x, c]) => c + ' ' + ((x + 2) / 7.1 * 100).toFixed(0) + '%').join(',') + ')';
// ---- the dashboard's viewer settings (same origin: localStorage 'fridge-ui-prefs') and its panel state ----
export function hostPrefs() { try { return JSON.parse(localStorage.getItem('fridge-ui-prefs') || '{}'); } catch (e) { return {}; } }
export function hostApp() { try { return (window.parent !== window && window.parent.__proteox) || null; } catch (e) { return null; } }
export const expandHost = () => { const h = hostApp(); if (h) h.setState({ pidOpen: true }); };
// calls onChange({ embedded, expanded, prefs, sel }) now and whenever the dashboard settings, panel state or the
// part selected in its device list change. Esc inside the frame does what Esc does in the dashboard.
export function watchHost(onChange) {
  let last = '';
  const tick = () => { const h = hostApp(), hs = h ? h.state || {} : {}, s = hs.sel;
    const st = { embedded: !!h, expanded: h ? !!hs.pidOpen : true, prefs: hostPrefs(), sel: s && s.kind ? { kind: s.kind, id: s.id } : null, guide: (h && h.guidePreview && h.guidePreview()) || null }, k = JSON.stringify(st);
    if (k !== last) { last = k; onChange(st); } };
  addEventListener('storage', tick); setInterval(tick, 250); tick();
  addEventListener('keydown', e => { const h = hostApp(); if (e.key === 'Escape' && h && h._key) h._key(e); });
}
// dashboard selection { kind, id } <-> part keys used in these drawings (valve / pump / gauge / switch ids, 'T:<channel>' for a stage row)
const PUMP_IDS = ['TP-01', 'FP-01', 'CP-01'];
export function selKeys(sel) {
  if (!sel) return [];
  if (sel.kind === 'gauge') return sel.id === '3CL-PG-01' ? ['3CL-PG-01', 'GT-01'] : [sel.id];
  if (sel.kind === 'temp') return ['T:' + sel.id, 'DR'];
  if (sel.kind === 'heater') return /^DRI-|^SRB-/.test(sel.id) ? ['DR'] : [];
  return [sel.id];
}
export function keyToSel(k) {
  if (!k) return null;
  if (k.startsWith('T:')) return { kind: 'temp', id: k.slice(2) };
  if (k === 'GT-01') return { kind: 'gauge', id: '3CL-PG-01' };
  if (k === 'NT-01') return { kind: 'gauge', id: '3CL-PG-06' };
  if (k === 'DR') return { kind: 'temp', id: 'DRI-MIX-S' };
  if (/PG-0\d$/.test(k)) return { kind: 'gauge', id: k };
  if (/^PS-0\d$/.test(k)) return { kind: 'ps', id: k };
  if (PUMP_IDS.includes(k)) return { kind: 'pump', id: k };
  if (/^(OVC-)?AV-0\d$|^(3SP-)?MV-0\d$/.test(k)) return { kind: 'valve', id: k };
  return null;   // relief valves etc. have no entry in the dashboard
}
// open the dashboard's detail card for a part, placed where it was clicked (frame coordinates → page coordinates)
export function selectInHost(sel, ev, clear) {
  const h = hostApp(); if (!h || !h.select) return false;
  if (!sel) { if (clear) h.setState({ sel: null, popAt: null }); return false; }
  let r = { left: 0, top: 0 }; try { if (window.frameElement) r = window.frameElement.getBoundingClientRect(); } catch (e) {}
  h.select(sel, ev ? { clientX: r.left + ev.clientX, clientY: r.top + ev.clientY } : null); return true;
}
// Significant digits as in Settings > Display (0 = the number as received); set from prefs / the live payload.
let DIG = 3;
export const setDigits = (prefs, L) => { const p = (prefs || {}).tempDigits, d = ((L || {}).display || {}).tempDigits; DIG = p != null ? p : d != null ? d : 3; };
// same SI formatting as the dashboard: mK, mPa, kPa …; Kelvin never goes above K
export function si(v, unit, digits) {
  if (typeof v !== 'number' || !isFinite(v)) return '—';
  const d = digits == null ? DIG : digits;
  let u = unit || ''; if (u === 'degC') u = '°C';
  const P = { '-15': 'f', '-12': 'p', '-9': 'n', '-6': 'µ', '-3': 'm', '0': '', '3': 'k', '6': 'M', '9': 'G' };
  const fixed = ['°C', '%', 'Hz', ''].includes(u), maxE = u === 'K' ? 0 : 9;
  let e = 0;
  if (!fixed && v !== 0) e = Math.max(-15, Math.min(maxE, Math.floor(Math.log10(Math.abs(v)) / 3) * 3));
  const fmt = x => { if (!(d > 0)) return String(+x.toFixed(6)); const s = x.toPrecision(d); return /e/.test(s) ? String(Math.round(x)) : s; };
  let s = fmt(v / Math.pow(10, e));
  if (!fixed && Math.abs(parseFloat(s)) >= 1000 && e < maxE) { e += 3; s = fmt(v / Math.pow(10, e)); }
  if (v === 0) s = '0';
  return s.replace('-', '−') + ' ' + P[e] + u;
}
// [number, unit] for readouts drawn as a big number with a small unit
export function siParts(v, u) { const s = si(v, u), i = s.lastIndexOf(' '); return i < 0 ? [s, ''] : [s.slice(0, i), s.slice(i + 1)]; }
// Same colours as the dashboard's limit grading: ok → ok/warn mix at the edge of the optimal band → warn → alarm.
export function gradeColor(r, L) {
  if (!r || typeof r.value !== 'number') return null;
  const c = ((L || {}).limits || {}).colors || {}, ok = c.ok || '#60A917', wn = c.warn || '#E3C800', al = c.alarm || '#E51400', g = r.grade;
  if (typeof g === 'number' && ['ok', 'warn', 'alarm'].includes(r.status) && [ok, wn, al].every(x => /^#[0-9a-f]{6}$/i.test(x))) {
    if (g <= 0.35) return mix(ok, wn, (g / 0.35) * 0.25);
    if (g <= 0.65) return mix(ok, wn, 0.25 + ((g - 0.35) / 0.3) * 0.75);
    return mix(wn, al, Math.min(1, (g - 0.65) / 0.35));
  }
  return c[r.status] || null;
}
// Colour as text: on light surfaces darken until it reads (≥ 3.6:1 against white), like the DS accent ink.
const lum = h => { const f = x => { x /= 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); }; const [r, g, b] = hx(h); return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
export function textInk(h, dark) {
  if (!h || !/^#[0-9a-f]{6}$/i.test(h) || dark) return h;
  let c = h; for (let t = 0.08; t < 0.7 && 1.05 / (lum(c) + 0.05) < 3.6; t += 0.08) c = mix(h, '#05070A', t);
  return c;
}

export const STREAMS = {
  main: ['#0050EF', 'Main circulation: still → TP-01 → FP-01 → CP-01 → NT-01 → condensing line'],
  bypass: ['#1BA1E2', 'Compressor bypass through AV-03 (CP-01 off)'],
  out: ['#FA6800', 'Tank outlet: GT-01 → MV-05 → AV-07 → pumping side'],
  ret: ['#AA00FF', 'Return to the tank: compressor side → AV-06 → GT-01'],
  svc: ['#D80073', 'Trap / service line: NT-01 outlet, MV-06, AV-08, 3SP panel'],
  jmp: ['#6D8764', 'Manual jumpers MV-02, MV-03 and relief RV-02 (normally closed)'],
  ovc: ['#647687', 'OVC pump-out through OVC-AV-01']
};
const STREAM_OF = { av03: 'bypass', av07: 'out', 't360-470': 'out', av06: 'ret', 'trap-line': 'svc', 's250-360': 'svc', mv06: 'svc', av08: 'svc', '3sp': 'svc', mv02: 'jmp', mv03: 'jmp', rv02: 'jmp' };
export const streamOf = (id, dir) => (id === 'mv05' ? (dir > 0 ? 'ret' : 'out') : STREAM_OF[id] || 'main');

export const AV_IDS = ['AV-01', 'AV-02', 'AV-03', 'AV-04', 'AV-05', 'AV-06', 'AV-07', 'AV-08'];
export const MV_NORMAL = { 'MV-01': 'N.O.', 'MV-02': 'N.C.', 'MV-03': 'N.C.', 'MV-04': 'N.O.', 'MV-05': 'N.O.', 'MV-06': 'N.C.', '3SP-MV-01': 'N.C.', '3SP-MV-02': 'N.C.' };

// Procedure previews (manual MAN-NS-0002 rev H). Not live: valve sets as the manual lists them.
export const PRESETS = {
  condensing: { title: 'Condensing', ref: 'Manual §8.1.2.3, p.180', valves: ['AV-01', 'AV-02', 'AV-04', 'AV-05', 'AV-07'], pumps: ['FP-01', 'CP-01'], src: ['GT'], snk: ['DRc'],
    text: 'Mixture is let out of GT-01 through AV-07 into the pumping side, compressed by FP-01 and CP-01, cleaned in NT-01 and condensed into the dilution unit. AV-07 toggles on PG-04 / PG-05 to limit the pump exhaust pressure. Ends when PG-01 < 1500 Pa.' },
  circOff: { title: 'Circulating · bypass off', ref: 'Manual §8.1.2.4, p.183', valves: ['AV-01', 'AV-02', 'AV-04', 'AV-05'], pumps: ['TP-01', 'FP-01', 'CP-01'], src: ['DRs'], snk: ['DRc'],
    text: '³He evaporates from the still, is pumped by TP-01 and FP-01, compressed by CP-01, cleaned in NT-01 and returned down the condensing line. The bypass turns off if PG-04 or PG-05 > 70.75 kPa, or the still heater > 25 mW.' },
  circOn: { title: 'Circulating · bypass on', ref: 'Manual §8.1.2.4, Table 26, p.184', valves: ['AV-01', 'AV-02', 'AV-03', 'AV-04', 'AV-05'], pumps: ['TP-01', 'FP-01'], src: ['DRs'], snk: ['DRc'],
    text: 'At low circulation rates AV-03 opens and CP-01 switches off to save run hours; FP-01 and TP-01 keep the mixture moving around the compressor. Needs PG-04 and PG-05 < 70.00 kPa and the still heater < 25 mW.' },
  collect: { title: 'Collect mix (warm-up)', ref: 'Manual §8.1.3.1, p.187', valves: ['AV-01', 'AV-02', 'AV-05', 'AV-06', 'AV-08'], pumps: ['FP-01', 'CP-01'], src: ['DRs', 'DRc'], snk: ['GT'], approx: true,
    text: 'With TP-01 stopped, FP-01 draws the mixture out of the still (through the turbo) and out of the condensing line and trap (AV-05, AV-08). CP-01 pushes it into GT-01 through AV-06. Ends when the tank is full (PG-01 about 84 kPa). Valve set as DECS ran it on 21 Dec 2026; DECS also equalises the tank and flushes in separate sub-steps.' },
  scrub: { title: 'Scrub the mixture', ref: 'Manual §11.4.1 a, p.284', valves: ['AV-02', 'AV-04', 'AV-07'], pumps: ['FP-01', 'CP-01'], manual: { 'MV-05': 1, 'MV-06': 1 }, src: ['GT'], snk: ['GT'],
    text: 'System warm, mixture in GT-01. Gas leaves through MV-05 (opened only slightly) and AV-07, is pumped by FP-01 and CP-01 through NT-01, and returns to the bottom of GT-01 through MV-06. Keep PG-03 in the 100–800 Pa range; run 3–12 h.' },
  restore: { title: 'Return scrubbed mixture', ref: 'Manual §11.4.1 b, p.286', valves: ['AV-02', 'AV-06', 'AV-08'], pumps: ['FP-01', 'CP-01'], manual: { 'MV-06': 0 }, src: ['NTo'], snk: ['GT'],
    text: 'AV-08 lets FP-01 empty the trap side; CP-01 pushes the gas into GT-01 through AV-06 until PG-06 stops falling and PG-01 reads about 84 kPa (tank full).' },
  traps: { title: 'Clean the cold traps', ref: 'Manual §8.2.7.1, p.218', valves: ['AV-05', 'AV-08'], pumps: [], manual: { 'MV-05': 0, '3SP-MV-02': 1, '3SP-MV-01': 1 }, src: ['NTo', 'DRc'], snk: ['SP'], external: true,
    text: 'System warm, mixture stored (MV-05 closed). A roughing pump on 3SP-VP-01 evacuates NT-01 through AV-08 and the PT1-stage trap through AV-05. At least 6 h (about 1 h with gentle heating to 80 °C).' }
};
export const MODES = [['live', 'Live'], null, ['condensing', 'Condensing'], ['circOff', 'Circulating'], ['circOn', 'Bypass on'], ['collect', 'Collect mix'], null, ['scrub', 'Scrub mix'], ['restore', 'Return mix'], ['traps', 'Clean traps']];

export const DESC = {
  'AV-01': 'Still line valve after the turbo pump (turbo exhaust → forepump side).',
  'AV-02': 'Forepump FP-01 inlet valve.',
  'AV-03': 'Compressor bypass. Opens when PG-04 and PG-05 < 70.00 kPa and the still heater < 25 mW; CP-01 then switches off (manual Table 26, p.184).',
  'AV-04': 'High-pressure side into the LN₂ cold trap NT-01.',
  'AV-05': 'Cold-trap outlet to the condensing line. Closing it suspends circulation (p.185).',
  'AV-06': 'Return into the mixture tank from the compressor side (collect mix, high-T buffering, p.184).',
  'AV-07': 'Mixture tank outlet into the pumping side ahead of FP-01. Toggled on PG-04 / PG-05 while condensing (p.181). PG-03 sits after it.',
  'AV-08': 'Trap / service line to the forepump inlet: evacuates NT-01 when cleaning traps or returning scrubbed mixture.',
  'OVC-AV-01': 'OVC pump-out valve to the pumping station on OVC-VP-01. Never opened automatically (p.176).',
  'MV-01': 'Manual valve, normally open, in series with relief RV-02.', 'MV-02': 'Manual jumper, normally closed: compressor exhaust → forepump inlet.',
  'MV-03': 'Manual jumper, normally closed: condensing line → pumping side after AV-01.', 'MV-04': 'Manual valve, normally open, at the CP-01 inlet.',
  'MV-05': 'Tank isolation, normally open. Close to store the mixture; open only slightly when scrubbing (p.285).',
  'MV-06': 'Tank bottom port to the trap / service line, normally closed (scrubbing return, p.284).',
  '3SP-MV-01': 'Service panel valve to port 3SP-VP-01 (external roughing pump), normally closed.',
  '3SP-MV-02': 'Service panel valve from the pumping side, normally closed.',
  'RV-02': 'In-line relief, turbo exhaust → mixture tank, 20.7 kPa (Table 1, p.27).', '3CL-RV-01': 'Still line relief to atmosphere, 303 kPa.',
  'RV-03': 'Tank GT-01 relief to atmosphere, 48.3 kPa.', 'RV-04': 'Cold trap NT-01 relief to atmosphere, 690 kPa.', 'RV-06': 'Condensing line inlet relief, 690 kPa.',
  'OVC-RV-01': 'OVC relief to atmosphere, 1.60 kPa.',
  'TP-01': 'Turbomolecular pump on the still line. Keeps the still pressure low so ³He evaporates from the still.',
  'FP-01': 'Forepump (scroll). Backs the turbo and drives the circulation.',
  'CP-01': 'Mixture compressor. Raises the pressure for condensing; bypassed through AV-03 at low circulation rates.',
  'NT-01': 'External LN₂ cold trap (charcoal at 77 K) on the high-pressure side, before the condensing line (p.50).',
  'GT-01': 'Mixture storage tank, 100 L nominal (~88 L STP mixture, ~20 % ³He). Outlet AV-07, return AV-06, bottom port MV-06.',
  'DR': 'Dilution unit, shown as a black box. Still outlet → pumping line; condensing line → mixing chamber.',
  'PS-02': 'Pressure switch: FP-01 power interlock at 21 kPa gauge.', 'PS-03': 'Pressure switch: CP-01 power interlock at 207 kPa gauge.',
  '3SP': 'Service valve panel (3SP): a roughing pump on 3SP-VP-01 reaches the circuit through 3SP-MV-01 / 3SP-MV-02.'
};

// ---- state + flow engine: the only copy; the dashboard (index.html: P&ID, main 3D) imports it too ----
const hold = m => Object.fromEntries(Object.entries(m || {}).map(([k, v]) => [k, v.normal !== 'closed']));   // manual valves: no sensor, normal position
// Condition on a source or sink: listed valves open / closed, and one pressure above / below another.
// A missing pressure never satisfies a comparison.
function holds(w, av, p) {
  if (!w) return true;
  if (w.open && !w.open.every(id => av[id])) return false;
  if (w.closed && !w.closed.every(id => av[id] === false)) return false;
  const m = w.margin || 0;
  if (w.pressureAbove && !(p(w.pressureAbove[0]) > p(w.pressureAbove[1]) + m)) return false;
  if (w.pressureBelow && !(p(w.pressureBelow[0]) < p(w.pressureBelow[1]) - m)) return false;
  return true;
}
// Live state from plain maps: av {id: open}, pump {id: running}, p(id) → Pa.
export function liveState(model, av, pump, p) {
  const src = (model.sources || []).filter(x => holds(x.when, av, p)), pass = {};
  model.edges.forEach(e => { if (e.pump && e.passWhenOff && !pump[e.pump]) pass[e.pump] = Math.sign(p(e.passWhenOff[0]) - p(e.passWhenOff[1])) || 0; });   // 1 a→b, -1 b→a
  return { av, pump, pass, mv: Object.assign(hold(model.manual), { '3SP-MV-01': false }), src: src.map(x => x.node), driven: src.filter(x => x.driven).map(x => x.node),
    snk: (model.sinks || []).filter(x => holds(x.when, av, p)).map(x => x.node), requirePump: true, ovcOpen: !!av['OVC-AV-01'] };
}
const liveMaps = L => { const av = {}, pump = {};
  Object.entries((L || {}).valves || {}).forEach(([k, v]) => { av[k] = v.actual === 'Open'; });
  Object.entries((L || {}).pumps || {}).forEach(([k, v]) => { pump[k] = v.actual === 'On'; });
  return { av, pump }; };
export function makeState(model, L, mode) {
  const pr = PRESETS[mode];
  if (pr) {
    const st = { av: {}, pump: {}, pass: {}, mv: Object.assign(hold(model.manual), { '3SP-MV-01': false }), src: pr.src, driven: [], snk: pr.snk, requirePump: !pr.external, ovcOpen: false };
    AV_IDS.forEach(k => { st.av[k] = pr.valves.includes(k); });
    PUMP_IDS.forEach(k => { st.pump[k] = pr.pumps.includes(k); });
    model.edges.forEach(e => { if (e.pump && e.passWhenOff && !st.pump[e.pump]) st.pass[e.pump] = 1; });
    Object.entries(pr.manual || {}).forEach(([k, v]) => { st.mv[k] = !!v; });
    return st;
  }
  const { av, pump } = liveMaps(L);
  return liveState(model, av, pump, id => ((L.pressures || {})[id] || {}).value);
}
// A step of a procedure (config/states/<fridge>.json) shown before it is done: the step's devices, the rest as they are now.
// guide = {devices: {id: open|closed|on|off|toggle}, flow: {from, to, driven}}
export function guideState(model, L, guide) {
  const { av, pump } = liveMaps(L), f = guide.flow || {}, pass = {};
  Object.entries(guide.devices || {}).forEach(([k, v]) => { if (/AV-/.test(k)) av[k] = v === 'open' || v === 'toggle'; else if (PUMP_IDS.includes(k)) pump[k] = v === 'on'; });
  const back = (f.to || []).includes('DRs');
  model.edges.forEach(e => { if (e.pump && e.passWhenOff && !pump[e.pump]) pass[e.pump] = back ? -1 : 1; });
  return { av, pump, pass, mv: Object.assign(hold(model.manual), { '3SP-MV-01': false }), src: f.from || [], driven: f.driven ? f.from || [] : [], snk: f.to || [], requirePump: true, ovcOpen: !!av['OVC-AV-01'] };
}
// Which procedure of the list the fridge is in now: the DECS state first, then (IDLE = run by hand) the
// valves and pumps. Returns a PRESETS key or null. fridge = {major, codes}, av / pump as in liveState.
export function detectProcedure(fridge, av, pump) {
  const [maj, min] = (fridge || {}).codes || [], name = (fridge || {}).major || '';
  const bypass = av['AV-03'] && !pump['CP-01'] ? 'circOn' : 'circOff';
  if (maj === 8000 || name === 'WARMING UP') return min === 9990 ? null : 'collect';   // 9990: mixture stored, just warming
  if (maj === 4000 || name === 'CONDENSING') return 'condensing';
  if (maj === 5000 || name === 'CIRCULATING') return bypass;
  if (maj === 100000 || name === 'CLEANING TRAP COLD') return 'traps';
  if (maj !== 0 && name !== 'IDLE') return null;
  const open = (...ids) => ids.every(id => av[id]), shut = (...ids) => ids.every(id => !av[id]);
  if (!pump['FP-01'] || !open('AV-02')) return null;
  if (pump['CP-01'] && open('AV-06') && shut('AV-04', 'AV-07')) return open('AV-01') ? 'collect' : open('AV-08') ? 'restore' : null;
  if (open('AV-01', 'AV-04', 'AV-05')) return pump['TP-01'] ? bypass : pump['CP-01'] && open('AV-07') ? 'condensing' : null;
  return null;
}
// Turbo speed in Hz (DECS session), or null
export const turboHz = L => { const r = ((((L || {}).pumps || {})['TP-01']) || {}).speed; return r && typeof r.value === 'number' ? r.value : null; };
// Pressure that counts as a full tank (Settings > State matrix)
export const tankFull = L => ((((L || {}).stateLogic || {}).setpoints) || {}).tankFull || 84000;
export const procedureName = k => (MODES.find(m => m && m[0] === k) || [])[1] || '';
// The mode list says what the live circuit is doing: "Live · Collect mix"
export function labelLive(sel, L) {
  const o = sel && sel.querySelector('option[value="live"]'); if (!o || !L) return;
  const m = liveMaps(L), n = procedureName(detectProcedure(L.fridge, m.av, m.pump)), t = n ? 'Live · ' + n : 'Live';
  if (o.textContent !== t) o.textContent = t;
}
const runs = (e, st) => !!e.pump && !!st.pump[e.pump];
// directions a pipe can pass gas: [a→b, b→a]
const ways = (e, st) => e.oneWay || runs(e, st) ? [1] : e.pump ? [(st.pass || {})[e.pump]] : [1, -1];
export const edgeOpen = (e, st) => (!e.valve || !!st.av[e.valve]) && (!e.manual || !!st.mv[e.manual]) && (!e.pump || runs(e, st) || !!(st.pass || {})[e.pump]);
// Gas moves along an open edge if it lies on a source→sink path that passes a running pump (or starts at a
// driven source: pressure alone). Running pumps and oneWay edges pass a→b only; dead-end branches are pruned first.
export function flowCalc(model, st) {
  const raw = model.edges.filter(e => edgeOpen(e, st)), term = new Set(st.src.concat(st.snk));
  let E = raw;
  for (let ch = true; ch;) {
    const deg = {}; E.forEach(e => { deg[e.a] = (deg[e.a] || 0) + 1; deg[e.b] = (deg[e.b] || 0) + 1; });
    const k = E.filter(e => !((deg[e.a] === 1 && !term.has(e.a)) || (deg[e.b] === 1 && !term.has(e.b)))); ch = k.length !== E.length; E = k;
  }
  const adj = {}, radj = {}, link = (u, v, e) => { (adj[u] = adj[u] || []).push({ v, e }); (radj[v] = radj[v] || []).push({ u, e }); };
  E.forEach(e => ways(e, st).forEach(d => (d > 0 ? link(e.a, e.b, e) : link(e.b, e.a, e))));
  // nodes reached from `starts` without using pipe `skip`; |1 = a running pump was passed on the way
  const walk = (starts, A, key, skip) => { const seen = new Set(), q = []; starts.forEach(([n, p]) => { seen.add(n + '|' + p); q.push([n, p]); });
    while (q.length) { const [u, p] = q.shift(); (A[u] || []).forEach(x => { if (x.e === skip) return; const n = x[key], np = p || (runs(x.e, st) ? 1 : 0), kk = n + '|' + np; if (!seen.has(kk)) { seen.add(kk); q.push([n, np]); } }); } return seen; };
  const S = st.src.map(n => [n, 0]).concat((st.driven || []).map(n => [n, 1])), K = st.snk.map(n => [n, 0]), res = {};
  E.forEach(e => { const F = walk(S, adj, 'v', e), B = walk(K, radj, 'u', e);   // in and out by other pipes: no going down a pipe and back up it
    for (const [u, v, dir] of [[e.a, e.b, 1], [e.b, e.a, -1]]) { if (!ways(e, st).includes(dir)) continue;
      for (const p of [0, 1]) for (const q of [0, 1]) if (!res[e.id] && F.has(u + '|' + p) && B.has(v + '|' + q) && (p || q || runs(e, st) || !st.requirePump)) res[e.id] = dir; } });
  return { res, rawOpen: new Set(raw.map(e => e.id)) };
}
// Nearest gauge for every node, walking only through open, non-pump edges.
export function nearestGauge(model, st, gaugeNodes) {
  const adj = {};
  model.edges.forEach(e => { if (e.pump || !edgeOpen(e, st)) return; (adj[e.a] = adj[e.a] || []).push(e.b); (adj[e.b] = adj[e.b] || []).push(e.a); });
  const near = {}, q = [];
  Object.entries(gaugeNodes).forEach(([g, n]) => { if (n && near[n] == null) { near[n] = g; q.push(n); } });
  while (q.length) { const u = q.shift(); (adj[u] || []).forEach(v => { if (near[v] == null) { near[v] = near[u]; q.push(v); } }); }
  return near;
}
export function sideInfo($, model, L, mode, st, res, used) {
  const pr = PRESETS[mode], f = L.fridge || {};
  $('state').textContent = (f.major || '—') + (f.minor ? ' · ' + f.minor : '');
  $('modeKind').textContent = mode === 'live' ? 'LIVE · READ-ONLY' : 'PROCEDURE PREVIEW · NOT LIVE';
  $('modeTitle').textContent = mode === 'live' ? 'Live circuit' : pr.title;
  $('modeRef').textContent = mode === 'live' ? 'Valves and pumps from DECS; manual valves at their N.O. / N.C. positions (they have no sensors).' : pr.ref + (pr.approx ? ' · main path, simplified' : '');
  const flowing = Object.keys(res).length;
  $('modeText').textContent = mode === 'live'
    ? (flowing ? 'Gas is moving through ' + flowing + ' pipe sections. ' : 'No open path from a source to a sink with a running pump: no gas is moving. ') + 'Pressures are live in every view.'
    : pr.text + ' Pressures shown are still the live readings.';
  const banner = $('banner'); banner.hidden = mode === 'live'; banner.textContent = mode === 'live' ? '' : 'PROCEDURE PREVIEW · NOT LIVE · ' + pr.ref.toUpperCase();
  $('openChips').innerHTML = AV_IDS.concat(Object.keys(MV_NORMAL)).filter(id => (id.startsWith('AV') ? st.av[id] : st.mv[id])).map(id => '<span class="chip' + (id.startsWith('AV') ? ' g' : '') + '">' + id + '</span>').join('') || '<span class="note">none</span>';
  $('pumpChips').innerHTML = ['TP-01', 'FP-01', 'CP-01'].filter(id => st.pump[id]).map(id => '<span class="chip g">' + id + '</span>').join('') || '<span class="note">none</span>';
  $('streamLegend').innerHTML = Object.entries(STREAMS).map(([k, [c, t]]) => '<div class="row" style="opacity:' + (used.has(k) || (k === 'ovc' && st.ovcOpen) ? 1 : 0.45) + '"><span class="sw" style="background:repeating-linear-gradient(90deg,' + c + ' 0 6px,' + c + '66 6px 10px)"></span>' + t + '</div>').join('');
  $('src').textContent = 'Source: ' + ((L.source || {}).fridge || '—') + ' · updated ' + new Date().toLocaleTimeString() + ' · topology: /api/flow-model (manual Fig. 48, no NT-01 bypass)';
}
export function buildModeButtons(box, current, onPick) {
  MODES.forEach(m => {
    if (!m) { const s = document.createElement('span'); s.className = 'sep'; box.appendChild(s); return; }
    const b = document.createElement('button'); b.textContent = m[1]; b.dataset.mode = m[0];
    b.onclick = () => onPick(m[0]); if (m[0] === current) b.classList.add('on'); box.appendChild(b);
  });
}
export const markMode = (box, mode) => box.querySelectorAll('button').forEach(x => x.classList.toggle('on', x.dataset.mode === mode));
