// One layout for both views: manual Fig. 48 (Proteox without the NT-01 bypass) turned landscape.
// 2D uses these coordinates directly (viewBox 1480 x 790); the 3D view maps x→X and y→Z.
// Edges are keyed by the flow-model edge ids (backend/config/flow/proteox-3cl.json).
// Grid: top line y=170 (pumping side), bottom line y=680 (return side); the jumpers MV-02 / MV-03
// and the tank lines are straight verticals between them, each valve sits at the middle of its run.

export const VIEW = { w: 1480, h: 790 };
export const PATH = {
  'still-in': [[210, 170], [360, 170]],
  tp: [[360, 170], [440, 170]],
  av01: [[440, 170], [540, 170]],
  'r172-196': [[540, 170], [880, 170]],
  'r196-270': [[880, 170], [1020, 170]],
  'r270-292': [[1020, 170], [1140, 170]],
  av02: [[1140, 170], [1240, 170]],
  fp: [[1240, 170], [1310, 170]],
  'fp-out': [[1310, 170], [1440, 170], [1440, 680]],
  mv04: [[1440, 680], [1370, 680]],
  cp: [[1370, 680], [1140, 680]],
  'l250-210': [[1140, 680], [1050, 680]],
  av03: [[1440, 680], [1440, 760], [1050, 760], [1050, 680]],
  'l210-196': [[1050, 680], [880, 680]],
  av04: [[880, 680], [760, 680]],
  nt01: [[760, 680], [640, 680]],
  av05: [[640, 680], [540, 680]],
  'cond-in': [[540, 680], [210, 680]],
  av06: [[880, 680], [880, 420]],
  mv05: [[880, 420], [790, 420]],
  't360-470': [[880, 420], [880, 300]],
  av07: [[880, 300], [880, 170]],
  rv02: [[440, 170], [440, 300], [880, 300]],
  'trap-line': [[640, 680], [640, 590]],
  's250-360': [[640, 590], [770, 590]],
  mv06: [[770, 460], [770, 590]],
  av08: [[770, 590], [1020, 590], [1020, 170]],
  '3sp': [[1020, 170], [1020, 118]],
  mv03: [[540, 680], [540, 170]],
  mv02: [[1140, 680], [1140, 170]]
};
// Pressure side of each line: high = pump exhaust → compressor → trap → condensing line;
// low = still line, pumping side and the tank / trap return lines (all carry mixture);
// svc = vacuum / service ports; jmp = normally-closed manual jumpers (solid when they carry gas).
export const HIGH = ['fp-out', 'mv04', 'cp', 'l250-210', 'av03', 'l210-196', 'av04', 'nt01', 'av05', 'cond-in', 'av06'];
export const SERVICE = ['3sp'];
export const JUMPER = ['mv02', 'mv03', 'rv02'];
export const lineClass = id => HIGH.includes(id) ? 'high' : SERVICE.includes(id) ? 'svc' : JUMPER.includes(id) ? 'jmp' : 'low';
// colours follow the dashboard: status-info cobalt, ³He light blue, amber, grey; [colour, width]
export const LINE = { high: ['#0050EF', 8], low: ['#5CB3FF', 6], svc: ['#F0A30A', 4], jmp: ['#8A9AA6', 2.5] };
// true crossings (bridges); every other meeting point is a junction
export const HOPS = { av08: [[880, 590]], rv02: [[540, 300]] };
// valves: [edge, x, y, kind] (each at the middle of its straight run)
export const VALVES = {
  'AV-01': ['av01', 490, 170, 'AV'], 'AV-02': ['av02', 1190, 170, 'AV'], 'AV-03': ['av03', 1245, 760, 'AV'], 'AV-04': ['av04', 820, 680, 'AV'],
  'AV-05': ['av05', 590, 680, 'AV'], 'AV-06': ['av06', 880, 505, 'AV'], 'AV-07': ['av07', 880, 235, 'AV'], 'AV-08': ['av08', 1020, 380, 'AV'],
  'MV-01': ['rv02', 440, 235, 'MV'], 'MV-02': ['mv02', 1140, 425, 'MV'], 'MV-03': ['mv03', 540, 425, 'MV'], 'MV-04': ['mv04', 1405, 680, 'MV'],
  'MV-05': ['mv05', 835, 420, 'MV'], 'MV-06': ['mv06', 770, 525, 'MV'], '3SP-MV-02': ['3sp', 1020, 144, 'MV'], 'RV-02': ['rv02', 710, 300, 'RV']
};
export const TWO_WAY = ['AV-01', 'AV-06', 'MV-05'];
export const REVERSE = ['MV-06'];   // normal flow is into the tank bottom (scrubbing return)
export const PUMPS = { 'TP-01': [400, 170, 'turbo'], 'FP-01': [1275, 170, 'scroll'], 'CP-01': [1255, 680, 'comp'] };
// gauges sit on the line; the reading is drawn beside it: [x, y, short label, side n|e|w, align start|end]
export const GAUGES = { '3CL-PG-02': [270, 170, 'PG-02', 'n', 'start'], '3CL-PG-03': [910, 170, 'PG-03', 'n', 'start'],
  '3CL-PG-04': [1440, 330, 'PG-04', 'w', 'end'], '3CL-PG-05': [1130, 680, 'PG-05', 'n', 'end'], '3CL-PG-06': [648, 590, 'PG-06', 'n', 'start'] };
// relief valves to atmosphere: [x, y, dx, dy, mount]; line-mounted ones start on the pipe, GT / NT ones on the vessel
export const RELIEF = { '3CL-RV-01': [240, 170, 0, -1], 'RV-06': [340, 680, 0, 1], 'RV-04': [737, 636, 1, -1, 'NT'], 'RV-03': [760, 380, 0, -1, 'GT'] };
export const SWITCHES = { 'PS-02': [1440, 440, 1, 0], 'PS-03': [1180, 680, 0, 1] };
// vessels / panels (2D boxes); the dilution unit is a tall box with the still line at its top and the condensing
// line at its bottom. port3: where the 3D view meets its round can.
export const DR = { x: 60, y: 120, w: 150, h: 600, still: [210, 170], cond: [210, 680], port3: { still: [210, 400], cond: [210, 440] } };
export const TANK = { x: 610, y: 380, w: 180, h: 80 };
export const ZONE = { x: 570, y: 330, w: 292, h: 170 };
export const TRAP = { x: 669, y: 642, w: 62, h: 92, cx: 700 };
// 3SP panel: 3SP-MV-02 (on the 3sp edge) → PG-01 → 3SP-MV-01 → VP-01 port, as in manual Fig. 48
export const SP3 = { x: 990, y: 14, w: 390, h: 104, path: [[1020, 118], [1020, 84], [1320, 84]], gauge: [1150, 84], valve: [1260, 84], port: [1320, 84] };
export const OVC = { path: [[135, 110], [135, 40], [330, 40]], valve: [238, 40], gauge: [135, 72], port: [330, 40] };
// procedure-preview call-outs: [edge, text, x, y, anchor]
export const CALLOUTS = [['av07', 'TANK OUTLET', 896, 262, 'start'], ['av06', 'TANK ⇄ COMPRESSOR SIDE', 866, 616, 'end'], ['av03', 'BYPASS AROUND CP-01', 1130, 740, 'middle'],
  ['av08', 'AV-08 → FP INLET', 950, 470, 'middle'], ['mv06', 'MV-06 → TANK', 700, 484, 'middle'], ['cond-in', 'CONDENSING LINE', 375, 654, 'middle'], ['still-in', 'STILL LINE', 300, 196, 'middle']];

// helpers shared by both renderers
export function dirAt(pts, x, y) {
  for (let i = 1; i < pts.length; i++) {
    const [x0, y0] = pts[i - 1], [x1, y1] = pts[i];
    if ((y0 === y1 && Math.abs(y - y0) < 1 && x >= Math.min(x0, x1) - 1 && x <= Math.max(x0, x1) + 1) ||
        (x0 === x1 && Math.abs(x - x0) < 1 && y >= Math.min(y0, y1) - 1 && y <= Math.max(y0, y1) + 1)) return [Math.sign(x1 - x0), Math.sign(y1 - y0)];
  }
  return [1, 0];
}
// junction points: where three or more pipe ends / tees meet
export function junctions() {
  const key = p => p[0] + ',' + p[1], count = {}, at = {};
  Object.values(PATH).forEach(pts => [pts[0], pts[pts.length - 1]].forEach(p => { count[key(p)] = (count[key(p)] || 0) + 1; at[key(p)] = p; }));
  return Object.keys(count).filter(k => count[k] >= 3).map(k => at[k]);
}
