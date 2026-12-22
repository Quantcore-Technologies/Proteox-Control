// Gas-flow rules and procedure detection (web/concepts/flow-common.js + config/flow/proteox-3cl.json).
// States and pressures are recorded ones from the fridge, December 2026.  Run:  node --test backend/tests/
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

globalThis.location = { search: '' };
const { makeState, guideState, flowCalc, detectProcedure, PRESETS } = await import(new URL('../../web/concepts/flow-common.js', import.meta.url));
const model = JSON.parse(readFileSync(new URL('../config/flow/proteox-3cl.json', import.meta.url), 'utf8'));

// open: automatic valves; on: pumps; pa: [PG-01 … PG-06]
const live = (open, on, pa, fridge = {}) => ({
  fridge,
  valves: Object.fromEntries([1, 2, 3, 4, 5, 6, 7, 8].map(n => ['AV-0' + n, { actual: open.includes(n) ? 'Open' : 'Closed' }])),
  pumps: Object.fromEntries(['TP-01', 'FP-01', 'CP-01'].map(p => [p, { actual: on.includes(p.slice(0, 2)) ? 'On' : 'Off' }])),
  pressures: Object.fromEntries(pa.map((v, i) => ['3CL-PG-0' + (i + 1), { value: v }]))
});
const flow = L => flowCalc(model, makeState(model, L, 'live')).res;
const detect = L => detectProcedure(L.fridge, Object.fromEntries(Object.entries(L.valves).map(([k, v]) => [k, v.actual === 'Open'])),
  Object.fromEntries(Object.entries(L.pumps).map(([k, v]) => [k, v.actual === 'On'])));
const has = (res, want) => Object.entries(want).forEach(([id, dir]) => assert.equal(res[id] || 0, dir, id));

test('warm-up, collecting mix: still and trap side -> FP-01 -> CP-01 -> tank', () => {
  const L = live([1, 2, 5, 6, 8], ['FP', 'CP'], [15326, 560, 173, 26168, 15466, 299], { major: 'WARMING UP', codes: [8000, 9000] });
  has(flow(L), { 'still-in': 1, tp: 1, av01: 1, av02: 1, fp: 1, 'fp-out': 1, mv04: 1, cp: 1, 'l210-196': 1, av06: 1, mv05: 1,
    'cond-in': -1, av05: -1, 'trap-line': 1, av08: 1, av04: 0, nt01: 0, av03: 0, av07: 0, 't360-470': 0, mv02: 0, mv03: 0 });
  assert.equal(detect(L), 'collect');
});
test('warm-up, tank and compressor gauges equal: gas still goes into the tank', () => {
  for (const [pg1, pg5] of [[17900, 17900], [18100, 17900]]) {
    has(flow(live([1, 2, 5, 6, 8], ['FP', 'CP'], [pg1, 480, 77, 22400, pg5, -229], { major: 'WARMING UP', codes: [8000, 9000] })),
      { 'still-in': 1, tp: 1, av08: 1, cp: 1, av06: 1, mv05: 1 });
  }
});
test('warm-up, turbo spinning down: only the trap side is pumped', () => {
  const L = live([1, 2, 5, 6, 8], ['FP', 'CP'], [2933, 2, 31, 9166, 3309, 200], { major: 'WARMING UP', codes: [8000, 8500] });
  has(flow(L), { 'still-in': 0, tp: 0, av08: 1, av05: -1, av06: 1, mv05: 1 });
});
test('warm-up, equalising: the trap side expands into the tank by pressure', () => {
  const L = live([1, 2, 4, 5, 6], ['FP', 'CP'], [1422, 2, 92, 21540, 4366, 16320], { major: 'WARMING UP', codes: [8000, 8000] });
  has(flow(L), { 'cond-in': -1, av05: -1, nt01: -1, av04: -1, av06: 1, mv05: 1, av08: 0, 'still-in': 0 });
});
test('warm-up, flushing: tank gas runs back through the stopped turbo into the still', () => {
  const L = live([1, 5, 6, 7, 8], ['FP', 'CP'], [21000, 3000, 5200, 20000, 20800, 200], { major: 'WARMING UP', codes: [8000, 9400] });
  has(flow(L), { mv05: -1, 't360-470': 1, av07: 1, av01: -1, tp: -1, 'still-in': -1, av02: 0, fp: 0 });
});
test('every step of every procedure previews its own flow', () => {
  const states = JSON.parse(readFileSync(new URL('../config/states/proteox-3cl.json', import.meta.url), 'utf8'));
  const now = live([1, 2, 3, 4, 5], ['TP', 'FP'], [11, 3, 490, 49307, 49295, 45018]);
  for (const p of states.procedures) for (const s of p.steps) {
    const { res } = flowCalc(model, guideState(model, now, s)), k = p.id + ' ' + s.id;
    if (!s.flow) { assert.deepEqual(res, {}, k); continue; }
    for (const [node, edge] of [['DRs', 'still-in'], ['DRc', 'cond-in'], ['GT', 'mv05']])
      assert.equal(!!res[edge], s.flow.from.includes(node) || s.flow.to.includes(node), k + ' ' + edge);
    if (s.flow.to.includes('GT')) assert.equal(res.mv05, 1, k); if (s.flow.from.includes('GT')) assert.equal(res.mv05, -1, k);
  }
});
test('mixture stored, only warming: no procedure', () => {
  assert.equal(detect(live([], [], [84000, 1, 1, 1, 1, 1], { major: 'WARMING UP', codes: [8000, 9990] })), null);
});
test('condensing: tank -> FP-01 -> CP-01 -> trap -> dilution unit', () => {
  const L = live([1, 2, 4, 5, 7], ['FP', 'CP'], [44849, 4160, 4040, 92265, 83476, 77237], { major: 'CONDENSING', codes: [4000, 4000] });
  has(flow(L), { mv05: -1, av07: 1, av02: 1, fp: 1, cp: 1, av04: 1, nt01: 1, av05: 1, 'cond-in': 1, av06: 0, av08: 0, 'trap-line': 0 });
  assert.equal(detect(L), 'condensing');
});
test('circulating by hand while DECS says IDLE: bypass on, tank idle', () => {
  const L = live([1, 2, 3, 4, 5, 7], ['TP', 'FP'], [11, 3, 490, 49307, 49295, 45018], { major: 'IDLE', codes: [0, 0] });
  has(flow(L), { 'still-in': 1, tp: 1, av03: 1, cp: 0, av04: 1, 'cond-in': 1, mv05: 0, av07: 0, av06: 0 });
  assert.equal(detect(L), 'circOn');
});
test('circulating, bypass off', () => {
  const L = live([1, 2, 4, 5], ['TP', 'FP', 'CP'], [11, 3, 490, 69000, 71000, 65000], { major: 'CIRCULATING', codes: [5000, 5000] });
  has(flow(L), { 'still-in': 1, tp: 1, cp: 1, av03: 0, av04: 1, 'cond-in': 1 });
  assert.equal(detect(L), 'circOff');
});
test('pumps off, equal pressures: nothing moves and nothing is detected', () => {
  const L = live([1, 2, 4, 5, 6], [], [30000, 30000, 30100, 30000, 30000, 30200], { major: 'IDLE', codes: [0, 0] });
  assert.deepEqual(flow(L), {});
  assert.equal(detect(L), null);
});
test('missing readings: only what the valves alone prove', () => {
  const L = live([1, 2, 5, 6, 8], ['FP', 'CP'], []);
  has(flow(L), { tp: 0, 'still-in': 0, av08: 1, av06: 1 });
  has(flow(live([1, 2, 4, 5, 6], ['FP', 'CP'], [])), { av06: 0, mv05: 0 });
});
test('every procedure preview still shows gas moving', () => {
  for (const k of Object.keys(PRESETS)) {
    const { res } = flowCalc(model, makeState(model, {}, k));
    assert.ok(Object.keys(res).length > 3, k);
    // the condensing preview draws the main path only (tank to dilution unit), not the still line
    PRESETS[k].valves.filter(v => k !== 'condensing' || v !== 'AV-01').forEach(v => { const e = model.edges.find(x => x.valve === v); assert.ok(res[e.id], k + ' ' + v); });
  }
});
