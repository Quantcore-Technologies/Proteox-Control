// Proteox gas circuit, isometric (three.js). Built from the same layout as the 2D schematic
// (flow-layout.js: x → X, y → Z) and the dashboard's design system. Read-only.
import * as THREE from 'three';
import { url, pColor, si, gradeColor, textInk, streamOf, DESC, MV_NORMAL, PRESETS, MODES, makeState, flowCalc, sideInfo, buildModeButtons, markMode, setDigits, labelLive, turboHz, tankFull, guideState, watchHost, expandHost, hostPrefs, selKeys, keyToSel, selectInHost } from './flow-common.js';
import { PATH, LINE, lineClass, VALVES, TWO_WAY, REVERSE, PUMPS, GAUGES, RELIEF, SWITCHES, DR, TANK, TRAP, SP3, OVC, dirAt, junctions } from './flow-layout.js';

const $ = id => document.getElementById(id);
const Q = new URLSearchParams(location.search), EMBED = Q.has('embed'), DARK = Q.get('theme') === 'dark';
if (Q.get('theme')) document.documentElement.setAttribute('data-theme', Q.get('theme'));
if (EMBED) document.documentElement.classList.add('embed');

// ---- layout mapping: 2D (x, y) → 3D (X, Z); pipes at Y0, jumpers / crossings raised -----------
const V = (x, y, z) => new THREE.Vector3(x, y, z);
const MX = x => (x - 740) / 40, MZ = y => (y - 430) / 40, Y0 = 0.6;
const RAISE = { rv02: 1.6, av08: 1.25 };   // the two true crossings (rv02 over mv03, av08 over av06)
// the still / condensing lines continue to the round can (the 2D box is taller than the can)
const PTS3 = id => id === 'still-in' ? [DR.port3.still].concat(PATH[id]) : id === 'cond-in' ? PATH[id].concat([DR.port3.cond]) : PATH[id];
const P3 = id => { const pts = PTS3(id), h = RAISE[id]; const flat = pts.map(([x, y]) => V(MX(x), h || Y0, MZ(y)));
  if (!h) return flat; return [V(flat[0].x, Y0, flat[0].z)].concat(flat, [V(flat[flat.length - 1].x, Y0, flat[flat.length - 1].z)]); };
const at3 = (edge, x, y) => V(MX(x), RAISE[edge] || Y0, MZ(y));
const dir3 = (edge, x, y) => { const [dx, dy] = dirAt(PATH[edge], x, y); return V(dx, 0, dy).normalize(); };
function midPoint(pts) { let L = 0; for (let i = 1; i < pts.length; i++) L += pts[i].distanceTo(pts[i - 1]); let s = 0;
  for (let i = 1; i < pts.length; i++) { const d = pts[i].distanceTo(pts[i - 1]); if (s + d >= L / 2) return pts[i - 1].clone().lerp(pts[i], (L / 2 - s) / d); s += d; } return pts[0].clone(); }

// ---- renderer, camera (true isometric, 90° steps), lights, floor -------------------------------
const canvas = $('c'), stage = $('stage');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true, alpha: EMBED });
renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap; renderer.outputColorSpace = THREE.SRGBColorSpace;
const BG = DARK ? '#0A0E13' : '#E9EDF0';
const scene = new THREE.Scene(); if (!EMBED) scene.background = new THREE.Color(BG);
const cam = new THREE.OrthographicCamera(-1, 1, 1, -1, -300, 500);
const ISO_EL = Math.atan(1 / Math.SQRT2), HOME = { az: Math.PI / 4, el: ISO_EL };
const view = { az: HOME.az, el: HOME.el, zoom: 1, target: V(0, 0, -1) };
scene.add(new THREE.HemisphereLight('#FFFFFF', DARK ? '#56626E' : '#C9D3DA', DARK ? 1.15 : 1.3));
const sun = new THREE.DirectionalLight('#FFFFFF', DARK ? 1.0 : 1.35); sun.position.set(-16, 40, 22); sun.target.position.set(0, 0, 0);
sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); Object.assign(sun.shadow.camera, { left: -34, right: 34, top: 26, bottom: -26, near: 1, far: 120 }); sun.shadow.bias = -0.0006;
scene.add(sun, sun.target);
const shadowCatcher = new THREE.Mesh(new THREE.PlaneGeometry(240, 240), new THREE.ShadowMaterial({ opacity: DARK ? 0.22 : 0.12 }));
shadowCatcher.rotation.x = -Math.PI / 2; shadowCatcher.position.y = 0.002; shadowCatcher.receiveShadow = true; scene.add(shadowCatcher);
const grid = (() => { const pts = []; for (let x = -40; x <= 40; x += 1.5) for (let z = -30; z <= 30; z += 1.5) pts.push(x, 0.01, z);
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pts, 3));
  return new THREE.Points(g, new THREE.PointsMaterial({ color: DARK ? '#3A4552' : '#AEBBC5', size: 2, sizeAttenuation: false })); })();
scene.add(grid);
// view options live in the dashboard's Settings > Display (same 'fridge-ui-prefs' store); the standalone page's ⚙ writes the same keys
const OPT = { shadows: true, grid: true, labels: 'key', flow: true };
let needsLabels = true, host = { embedded: false, expanded: true, prefs: {}, sel: null }, userMoved = false;
const collapsed = () => host.embedded && !host.expanded;
function readOpts(p) { OPT.flow = p.pipeFlow !== false; OPT.shadows = p.isoShadows !== false; OPT.grid = p.isoGrid !== false; OPT.labels = ['key', 'all', 'off'].includes(p.isoLabels) ? p.isoLabels : 'key'; }
function saveOpts() { try { const p = hostPrefs(); Object.assign(p, { isoShadows: OPT.shadows, isoGrid: OPT.grid, isoLabels: OPT.labels }); localStorage.setItem('fridge-ui-prefs', JSON.stringify(p)); } catch (e) {} }
function applyOpts() { sun.castShadow = OPT.shadows; shadowCatcher.visible = OPT.shadows; grid.visible = OPT.grid && !collapsed(); needsLabels = true; }
readOpts(hostPrefs());

function placeCam() {
  const w = stage.clientWidth, h = stage.clientHeight; if (!w || !h) return;
  renderer.setSize(w, h, false);
  const halfH = 14 / view.zoom, a = w / h;
  Object.assign(cam, { left: -halfH * a, right: halfH * a, top: halfH, bottom: -halfH });
  const r = 120, c = Math.cos(view.el);
  cam.position.set(view.target.x + Math.sin(view.az) * c * r, view.target.y + Math.sin(view.el) * r, view.target.z + Math.cos(view.az) * c * r);
  cam.lookAt(view.target); cam.updateProjectionMatrix(); cam.updateMatrixWorld();
}
function fitView() {
  view.zoom = 1; view.target.set(0, 0, -1); placeCam();
  const inv = cam.matrixWorldInverse; let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
  for (const x of [-17, 18.3]) for (const y of [0, 5]) for (const z of [-10.5, 8.5]) { const q = V(x, y, z).applyMatrix4(inv); x0 = Math.min(x0, q.x); x1 = Math.max(x1, q.x); y0 = Math.min(y0, q.y); y1 = Math.max(y1, q.y); }
  const a = stage.clientWidth / Math.max(1, stage.clientHeight);
  view.zoom = Math.min(14 / ((y1 - y0) / 2 + 0.8), 14 * a / ((x1 - x0) / 2 + 0.6));
  const right = V(0, 0, 0).setFromMatrixColumn(cam.matrixWorld, 0), up = V(0, 0, 0).setFromMatrixColumn(cam.matrixWorld, 1);
  view.target.addScaledVector(right, (x0 + x1) / 2).addScaledVector(up, (y0 + y1) / 2 + 0.5);
  placeCam(); needsLabels = true;
}
let rotAnim = null;
function rotate(k) {
  const from = view.az, to = Math.round((view.az - Math.PI / 4) / (Math.PI / 2)) * (Math.PI / 2) + Math.PI / 4 + k * Math.PI / 2, t0 = performance.now(), tg = view.target.clone();
  rotAnim = now => { const t = Math.min(1, (now - t0) / 320), e = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2; view.az = from + (to - from) * e; placeCam(); needsLabels = true; if (t >= 1) { rotAnim = null; fitView(); } };
}

// ---- materials -----------------------------------------------------------------------------------------
const STEEL = DARK ? '#8B97A3' : '#E6EBEF';   // dark theme: light-grey steel so the shading reads on the dark floor
const M = {
  steel: new THREE.MeshStandardMaterial({ color: STEEL, roughness: 0.42, metalness: 0.12 }),
  tank: new THREE.MeshStandardMaterial({ color: STEEL, roughness: 0.42, metalness: 0.12 }),   // tinted with gas by PG-01 / 84 kPa
  flange: new THREE.MeshStandardMaterial({ color: DARK ? '#A9B4BE' : '#C9D3DA', roughness: 0.4, metalness: 0.2 }),
  ink: new THREE.MeshStandardMaterial({ color: '#05070A', roughness: 0.5, metalness: 0.2 }),
  grey: new THREE.MeshStandardMaterial({ color: '#8A9AA6', roughness: 0.5, metalness: 0.3 }),
  amber: new THREE.MeshStandardMaterial({ color: '#F0A30A', roughness: 0.5 }),
  glass: new THREE.MeshStandardMaterial({ color: '#D7EEFD', roughness: 0.1, transparent: true, opacity: 0.32, depthWrite: false }),
  ln2: new THREE.MeshStandardMaterial({ color: '#7CC4FF', transparent: true, opacity: 0.55, depthWrite: false }),
  board: new THREE.MeshStandardMaterial({ color: DARK ? '#3A444F' : '#FFFFFF', roughness: 0.8 }),
  ok: new THREE.MeshStandardMaterial({ color: '#60A917', emissive: '#60A917', emissiveIntensity: 0.4 }),
  alarm: new THREE.MeshStandardMaterial({ color: '#E51400', emissive: '#E51400', emissiveIntensity: 0.4 })
};
const SHUT = DARK ? '#7A8793' : '#DDE5EA', ACCENT = '#C5F843';
const chevCanvas = document.createElement('canvas'); chevCanvas.width = 64; chevCanvas.height = 64;
{ const g = chevCanvas.getContext('2d'); g.fillStyle = '#000'; g.fillRect(0, 0, 64, 64); g.strokeStyle = '#fff'; g.lineWidth = 9; g.lineCap = 'round'; g.lineJoin = 'round';
  g.beginPath(); g.moveTo(12, 46); g.lineTo(32, 22); g.lineTo(52, 46); g.stroke(); }
const chevTex = new THREE.CanvasTexture(chevCanvas); chevTex.wrapS = chevTex.wrapT = THREE.RepeatWrapping;
const animTex = [];
function flowMat(color, len) {
  if (!OPT.flow) return new THREE.MeshStandardMaterial({ color, roughness: 0.4 });
  const t = chevTex.clone(); t.needsUpdate = true; t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(2, Math.max(1, len / 0.75)); animTex.push(t);
  return new THREE.MeshStandardMaterial({ color, emissive: '#FFFFFF', emissiveMap: t, emissiveIntensity: 0.85, roughness: 0.4 });
}

// ---- geometry helpers ------------------------------------------------------------------------------------
const UP = V(0, 1, 0), pickables = [];
function cyl(a, b, r, mat, grp, open = true) {
  const d = b.clone().sub(a), len = d.length(); if (len < 1e-4) return null;
  const m = new THREE.Mesh(new THREE.CylinderGeometry(r, r, len, 20, 1, open), mat);
  m.position.copy(a).addScaledVector(d, 0.5); m.quaternion.setFromUnitVectors(UP, d.normalize()); m.castShadow = true; grp.add(m); return m;
}
function ball(p, r, mat, grp) { const m = new THREE.Mesh(new THREE.SphereGeometry(r, 18, 12), mat); m.position.copy(p); m.castShadow = true; grp.add(m); return m; }
function box(c, w, h, d, mat, grp) { const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat); m.position.copy(c); m.castShadow = true; m.receiveShadow = true; grp.add(m); return m; }
const tagged = (key, g) => { g.userData.key = key; pickables.push(g); scene.add(g); return g; };
const sideOf = d => (Math.abs(d.y) > 0.8 ? V(1, 0, 0) : UP.clone());

// valves: one-way = cone closing onto a flat seat; two-way = double cone
const VOBJ = {};
function makeValve(id, kind, pos, dir, two) {
  const g = tagged(id, new THREE.Group()), up = sideOf(dir), body = new THREE.MeshStandardMaterial({ color: SHUT, roughness: 0.45 });
  if (two) for (const s of [-1, 1]) { const c = new THREE.Mesh(new THREE.ConeGeometry(0.34, 0.5, 24), body); c.quaternion.setFromUnitVectors(UP, dir.clone().multiplyScalar(-s)); c.position.copy(pos).addScaledVector(dir, 0.25 * s); c.castShadow = true; g.add(c); }
  else { const c = new THREE.Mesh(new THREE.ConeGeometry(0.36, 0.52, 24), body); c.quaternion.setFromUnitVectors(UP, dir); c.position.copy(pos).addScaledVector(dir, -0.06); c.castShadow = true; g.add(c);
    const seat = new THREE.Mesh(new THREE.CylinderGeometry(0.4, 0.4, 0.06, 28), M.ink); seat.quaternion.setFromUnitVectors(UP, dir); seat.position.copy(pos).addScaledVector(dir, 0.22); g.add(seat); }
  const top = pos.clone().addScaledVector(up, 0.55); cyl(pos, top, 0.045, M.ink, g, false);
  let cap;
  if (kind === 'AV') { cap = new THREE.Mesh(new THREE.CylinderGeometry(0.26, 0.26, 0.2, 24), body); cap.quaternion.setFromUnitVectors(UP, up); cap.position.copy(top).addScaledVector(up, 0.1); }
  else if (kind === 'MV') { cap = new THREE.Mesh(new THREE.TorusGeometry(0.26, 0.05, 10, 28), M.ink); cap.quaternion.setFromUnitVectors(V(0, 0, 1), up); cap.position.copy(top); }
  else { cap = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.14, 0.5, 14), M.amber); cap.quaternion.setFromUnitVectors(UP, up); cap.position.copy(top).addScaledVector(up, 0.1); }
  cap.castShadow = true; g.add(cap);
  VOBJ[id] = { kind, top: top.clone().addScaledVector(up, 0.3), set(open) { const o = open && kind !== 'RV'; body.color.set(o ? ACCENT : SHUT); body.emissive.set(o ? ACCENT : '#000'); body.emissiveIntensity = o ? 0.15 : 0; } };
  return VOBJ[id];
}
// pumps: running = accent ring + spinning rotor
const POBJ = {};
function makePump(id, kind, pos) {
  const g = tagged(id, new THREE.Group()), rotor = new THREE.Group(); g.add(rotor);
  const ring = new THREE.Mesh(new THREE.TorusGeometry(1.0, 0.07, 10, 40), new THREE.MeshStandardMaterial({ color: SHUT })); ring.rotation.x = Math.PI / 2; ring.position.set(pos.x, 0.08, pos.z); g.add(ring);
  if (kind === 'turbo') {
    const b = new THREE.Mesh(new THREE.CylinderGeometry(0.72, 0.8, 1.6, 32), M.steel); b.position.set(pos.x, 0.85, pos.z); b.castShadow = true; g.add(b);
    const top = new THREE.Mesh(new THREE.CylinderGeometry(0.75, 0.75, 0.08, 32), M.ink); top.position.set(pos.x, 1.68, pos.z); g.add(top);
    for (let i = 0; i < 8; i++) { const bl = new THREE.Mesh(new THREE.BoxGeometry(0.6, 0.04, 0.13), M.flange); bl.position.set(Math.cos(i * Math.PI / 4) * 0.34, 0, Math.sin(i * Math.PI / 4) * 0.34); bl.rotation.y = -i * Math.PI / 4; bl.rotation.x = 0.5; rotor.add(bl); }
    rotor.position.set(pos.x, 1.76, pos.z); rotor.userData.axis = 'y';
  } else if (kind === 'scroll') {
    box(V(pos.x, 0.75, pos.z), 1.5, 1.3, 1.3, M.steel, g); box(V(pos.x, 1.45, pos.z), 1.0, 0.1, 0.8, M.ink, g);
    const d = new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.42, 0.07, 6), M.ink); d.rotation.x = Math.PI / 2; rotor.add(d); rotor.position.set(pos.x, 0.75, pos.z + 0.69); rotor.userData.axis = 'z';
  } else {
    box(V(pos.x, 0.7, pos.z), 1.7, 1.2, 1.4, M.steel, g);
    const dome = new THREE.Mesh(new THREE.SphereGeometry(0.58, 24, 12, 0, Math.PI * 2, 0, Math.PI / 2), M.steel); dome.position.set(pos.x, 1.3, pos.z); dome.castShadow = true; g.add(dome);
    const d = new THREE.Mesh(new THREE.CylinderGeometry(0.45, 0.45, 0.08, 5), M.ink); d.rotation.x = Math.PI / 2; rotor.add(d); rotor.position.set(pos.x, 0.7, pos.z + 0.74); rotor.userData.axis = 'z';
  }
  POBJ[id] = { rotor, ring, on: false, top: V(pos.x, 2.0, pos.z), set(on) { this.on = on; ring.material.color.set(on ? ACCENT : SHUT); ring.material.emissive.set(on ? ACCENT : '#000'); ring.material.emissiveIntensity = on ? 0.4 : 0; } };
}

// ---- static plant -----------------------------------------------------------------------------------------
const GOBJ = {}, DECOR = {}, TANKPOS = V(0, 0, 0), DRTOP = V(0, 0, 0);
function onEdge(x, y) { return Object.keys(PATH).find(k => PATH[k].some((p, i) => { if (!i) return false; const [x0, y0] = PATH[k][i - 1], [x1, y1] = p;
  return (y0 === y1 && y === y0 && x >= Math.min(x0, x1) && x <= Math.max(x0, x1)) || (x0 === x1 && x === x0 && y >= Math.min(y0, y1) && y <= Math.max(y0, y1)); })); }
function gaugeAt(id, p, d) {
  const g = tagged(id, new THREE.Group()), mat = new THREE.MeshStandardMaterial({ color: '#B9C6D0', roughness: 0.4 });
  if (d) { const sl = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.28, 0.7, 24), mat); sl.quaternion.setFromUnitVectors(UP, d); sl.position.copy(p); g.add(sl); }
  const head = p.clone().add(V(0, d ? 0.8 : 0.55, 0)); cyl(p, head, 0.04, M.ink, g, false);
  const dial = new THREE.Mesh(new THREE.CylinderGeometry(0.3, 0.3, 0.14, 28), mat); dial.position.copy(head); dial.castShadow = true; g.add(dial);
  GOBJ[id] = { mat, head };
}
function buildStatic() {
  // dilution unit: steel cryostat can with top flange and stage rings; stubs to the still / condensing ports
  const drX = MX(DR.x + DR.w / 2), drZ = MZ(DR.y + DR.h / 2), drR = DR.w / 80, drH = 5.2, dr = tagged('DR', new THREE.Group());
  const can = new THREE.Mesh(new THREE.CylinderGeometry(drR, drR, drH - 0.6, 48), M.steel); can.position.set(drX, 0.6 + (drH - 0.6) / 2, drZ); can.castShadow = true; dr.add(can);
  const bottom = new THREE.Mesh(new THREE.SphereGeometry(drR, 48, 16, 0, Math.PI * 2, Math.PI / 2, Math.PI / 2), M.steel); bottom.scale.y = 0.4; bottom.position.set(drX, 0.6, drZ); bottom.castShadow = true; dr.add(bottom);
  const fl = new THREE.Mesh(new THREE.CylinderGeometry(drR + 0.3, drR + 0.3, 0.22, 48), M.flange); fl.position.set(drX, drH, drZ); fl.castShadow = true; dr.add(fl);
  [1.5, 2.2, 2.9, 3.6, 4.3].forEach(h => { const ring = new THREE.Mesh(new THREE.TorusGeometry(drR + 0.01, 0.025, 8, 48), M.grey); ring.rotation.x = Math.PI / 2; ring.position.set(drX, h, drZ); dr.add(ring); });
  [DR.port3.still, DR.port3.cond].forEach(([x, y]) => { const p = V(MX(x), Y0, MZ(y)), c = V(drX, Y0, drZ), d = p.clone().sub(c).normalize(); cyl(c.clone().addScaledVector(d, drR - 0.05), p, 0.17, M.flange, dr); });
  DRTOP.set(drX, drH + 0.3, drZ);
  DECOR.ovc = [V(drX, Y0, drZ - drR + 0.05)].concat(OVC.path.slice(1).map(([x, y]) => V(MX(x), Y0, MZ(y))));
  // mixture tank GT-01: horizontal cylinder on saddles
  const tk = tagged('GT-01', new THREE.Group()), tcx = MX(TANK.x + TANK.w / 2), tcz = MZ(TANK.y + TANK.h / 2), tr = 1.0, tl = TANK.w / 40 - 2 * tr;
  const tank = new THREE.Mesh(new THREE.CapsuleGeometry(tr, tl, 12, 32), M.tank); tank.rotation.z = Math.PI / 2; tank.position.set(tcx, tr + 0.05, tcz); tank.castShadow = true; tk.add(tank);
  [-1, 1].forEach(s => box(V(tcx + s * tl * 0.36, 0.22, tcz), 0.26, 0.44, tr * 1.6, M.ink, tk));
  [-1, 1].forEach(s => { const seam = new THREE.Mesh(new THREE.TorusGeometry(tr + 0.01, 0.022, 8, 40), M.grey); seam.rotation.y = Math.PI / 2; seam.position.set(tcx + s * tl * 0.5, tr + 0.05, tcz); tk.add(seam); });
  TANKPOS.set(tcx, 2 * tr + 0.1, tcz);
  // LN2 cold trap NT-01: dewar with liquid and a coil around the trunk
  const nt = tagged('NT-01', new THREE.Group()), ncx = MX(TRAP.cx), ncz = MZ(PATH.nt01[0][1]);
  const shell = new THREE.Mesh(new THREE.CylinderGeometry(0.8, 0.8, 2.2, 40, 1, true), M.glass); shell.position.set(ncx, 1.1, ncz); nt.add(shell);
  const liq = new THREE.Mesh(new THREE.CylinderGeometry(0.74, 0.74, 1.5, 40), M.ln2); liq.position.set(ncx, 0.78, ncz); nt.add(liq);
  const ntop = new THREE.Mesh(new THREE.CylinderGeometry(0.9, 0.9, 0.12, 40), M.flange); ntop.position.set(ncx, 2.22, ncz); ntop.castShadow = true; nt.add(ntop);
  const helix = new THREE.CatmullRomCurve3(Array.from({ length: 48 }, (_, i) => V(ncx - 1.1 + i * (2.2 / 47), Y0 + Math.sin(i * 0.8) * 0.36, ncz + Math.cos(i * 0.8) * 0.36)));
  nt.add(new THREE.Mesh(new THREE.TubeGeometry(helix, 160, 0.06, 8, false), M.ink));
  // 3SP service panel: a board at the back with its own line, valve, port and gauge
  const sp = tagged('3SP', new THREE.Group()), spz = MZ(SP3.y + 14);
  box(V(MX(SP3.x + SP3.w / 2), 1.6, spz), SP3.w / 40, 3.2, 0.18, M.board, sp);
  const [sp0, , sp2] = SP3.path, spy = 1.8, onBoard = x => V(MX(x), spy, spz + 0.2);
  DECOR.sp = [V(MX(sp0[0]), Y0, MZ(sp0[1])), V(MX(sp0[0]), Y0, spz + 0.2), onBoard(sp0[0]), onBoard(sp2[0])];
  // pumps, valves
  Object.entries(PUMPS).forEach(([id, [x, y, kind]]) => makePump(id, kind, V(MX(x), 0, MZ(y))));
  Object.entries(VALVES).forEach(([id, [edge, x, y, kind]]) => { let d = dir3(edge, x, y); if (REVERSE.includes(id)) d = d.negate(); makeValve(id, kind, at3(edge, x, y), d, TWO_WAY.includes(id)); });
  makeValve('OVC-AV-01', 'AV', V(MX(OVC.valve[0]), Y0, MZ(OVC.valve[1])), V(1, 0, 0), false);
  makeValve('3SP-MV-01', 'MV', onBoard(SP3.valve[0]), V(1, 0, 0), false);
  [[V(MX(OVC.port[0]), Y0, MZ(OVC.port[1]))], [onBoard(SP3.port[0])]].forEach(([p]) => { const f = new THREE.Mesh(new THREE.CylinderGeometry(0.34, 0.34, 0.14, 24), M.ink); f.quaternion.setFromUnitVectors(UP, V(1, 0, 0)); f.position.copy(p); scene.add(f); });
  // relief valves (amber spring caps) and pressure switches
  // line-mounted ones branch off the pipe; RV-03 / RV-04 stand on the tank / trap lid
  const tankTop = X => { const o = Math.abs(X - tcx) - tl / 2; return 0.05 + tr + (o <= 0 ? tr : Math.sqrt(Math.max(0, tr * tr - o * o))); };
  Object.entries(RELIEF).forEach(([id, [x, y, dx, dy, mount]]) => { const g = tagged(id, new THREE.Group());
    let a, b;
    if (mount === 'GT') { const X = MX(x); a = V(X, tankTop(X) - 0.08, tcz); b = V(X, tankTop(X) + 0.5, tcz); }
    else if (mount === 'NT') { a = V(ncx + 0.42, 2.2, ncz - 0.34); b = a.clone().add(V(0, 0.55, 0)); }
    else { a = V(MX(x), Y0, MZ(y)); b = V(MX(x + dx * 22), Y0, MZ(y + dy * 22)); }
    cyl(a, b, 0.07, M.grey, g, false); if (!mount) ball(a, 0.1, M.grey, g); const s = new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.11, 0.42, 12), M.amber); s.position.copy(b).add(V(0, 0.24, 0)); s.castShadow = true; g.add(s); });
  Object.entries(SWITCHES).forEach(([id, [x, y, dx, dy]]) => { const g = tagged(id, new THREE.Group()), a = V(MX(x), Y0, MZ(y)), b = V(MX(x + dx * 26), Y0, MZ(y + dy * 26));
    cyl(a, b, 0.06, M.grey, g, false); GOBJ[id] = { face: box(b.clone().add(V(0, 0.12, 0)), 0.4, 0.4, 0.4, M.ok, g) }; });
  // gauges: sleeve in the line + dial head
  Object.entries(GAUGES).forEach(([id, [x, y]]) => { const e = onEdge(x, y); gaugeAt(id, at3(e, x, y), dir3(e, x, y)); });
  gaugeAt('3CL-PG-01', TANKPOS.clone().add(V(0.8, -0.15, 0)));
  gaugeAt('3SP-PG-01', onBoard(SP3.gauge[0]), V(1, 0, 0));   // between 3SP-MV-02 and 3SP-MV-01
  gaugeAt('OVC-PG-01', V(MX(OVC.gauge[0]), Y0, MZ(OVC.gauge[1])), V(0, 0, 1));
}

// ---- labels (HTML) on leader lines that follow the isometric axes ----------------------------------------
const labels = new Map(), PRI = { big: 0, gauge: 1, stream: 2, pump: 2.5, dev: 3 };
function label(key, pos, cls, html, group) {
  let l = labels.get(key);
  if (!l) { const el = document.createElement('div'); $('labels').appendChild(el); l = { el, pos: pos.clone(), html: '', cls: '' }; labels.set(key, l); }
  l.pos.copy(pos); if (l.html !== html) { l.el.innerHTML = html; l.html = html; l.w = null; }
  if (l.cls !== cls) { l.el.className = 'lb ' + cls; l.cls = cls; l.w = null; } l.group = group; l.hidden = false; return l;
}
const LEAD = ['+x', '-z', '-x', '+z'], LEAD_H = [1.2, 2.2, 3.2];
function placeLabels() {
  if (!needsLabels) return; needsLabels = false;
  const w = stage.clientWidth, h = stage.clientHeight, placed = [], lines = [];
  const scr = p => { const v = p.clone().project(cam); return [(v.x + 1) / 2 * w, (1 - v.y) / 2 * h]; };
  const hit = r => placed.some(p => r.x0 < p.x1 + 4 && r.x1 > p.x0 - 4 && r.y0 < p.y1 + 3 && r.y1 > p.y0 - 3);
  const selSet = new Set(selKeys(host.sel)), part = k => k.startsWith('d:') ? ({ DR: 'DR', GT: 'GT-01', NT: 'NT-01' })[k.slice(2)] : k.slice(2);
  labels.forEach((l, k) => { l.sel = selSet.has(part(k)); l.el.classList.toggle('sel', l.sel); });
  [...labels.values()].sort((a, b) => (b.sel - a.sel) || (PRI[a.group] - PRI[b.group])).forEach(l => {
    const small = collapsed() || w < 760 || h < 340;   // collapsed / small panel: only the dilution unit (MXC) and the flow call-outs
    const show = l.sel || (!l.hidden && OPT.labels !== 'off' && (OPT.labels === 'all' || l.group !== 'dev') && (!small || l.group === 'big' || l.group === 'stream'));
    if (!show) { l.el.style.display = 'none'; return; }
    l.el.style.display = '';
    if (l.w == null) { l.w = l.el.offsetWidth; l.h = l.el.offsetHeight; }
    const [ax, ay] = scr(l.pos);
    if (l.group === 'stream') { const r = { x0: ax - l.w / 2, x1: ax + l.w / 2, y0: ay - l.h / 2, y1: ay + l.h / 2 };
      if (hit(r)) { l.el.style.display = 'none'; return; } placed.push(r); l.el.style.transform = 'translate(' + ax.toFixed(1) + 'px,' + ay.toFixed(1) + 'px) translate(-50%,-50%)'; return; }
    let best = null;
    for (const hh of LEAD_H) { for (const d of LEAD) {
      const elbow = l.pos.clone().add(V(0, hh, 0)), end = elbow.clone().add(d === '+x' ? V(1.2, 0, 0) : d === '-x' ? V(-1.2, 0, 0) : d === '+z' ? V(0, 0, 1.2) : V(0, 0, -1.2));
      const [ex, ey] = scr(elbow), [tx, ty] = scr(end), right = tx >= ex;
      const r = right ? { x0: tx, x1: tx + l.w, y0: ty - l.h / 2, y1: ty + l.h / 2 } : { x0: tx - l.w, x1: tx, y0: ty - l.h / 2, y1: ty + l.h / 2 };
      if (r.x0 > 2 && r.x1 < w - 2 && r.y0 > 2 && r.y1 < h - 2 && !hit(r)) { best = { r, ex, ey, tx, ty, right }; break; }
    } if (best) break; }
    if (!best) { l.el.style.display = 'none'; return; }
    placed.push(best.r);
    lines.push('<polyline points="' + ax.toFixed(1) + ',' + ay.toFixed(1) + ' ' + best.ex.toFixed(1) + ',' + best.ey.toFixed(1) + ' ' + best.tx.toFixed(1) + ',' + best.ty.toFixed(1) + '"/><circle cx="' + ax.toFixed(1) + '" cy="' + ay.toFixed(1) + '" r="2.6"/>');
    l.el.style.transform = 'translate(' + best.tx.toFixed(1) + 'px,' + best.ty.toFixed(1) + 'px) translate(' + (best.right ? '0' : '-100%') + ',-50%)';
  });
  $('leaders').innerHTML = lines.join('');
}

// ---- dynamic layer: pipes with flow, device states, labels ------------------------------------------------
let dyn = new THREE.Group(); scene.add(dyn);
let model = null, L = null, mode = 'live';
const todoBoxes = [], labelled = new Set();
const KEEP = new Set(Object.values(M));
function clearDyn() { dyn.traverse(o => { if (o.geometry) o.geometry.dispose(); if (o.material && !KEEP.has(o.material)) { if (o.material.emissiveMap) o.material.emissiveMap.dispose(); o.material.dispose(); } }); scene.remove(dyn); dyn = new THREE.Group(); scene.add(dyn); animTex.length = 0; }
function drawPipe(pts, r, matFn) {
  for (let i = 1; i < pts.length; i++) cyl(pts[i - 1], pts[i], r, matFn(pts[i].distanceTo(pts[i - 1])), dyn);
  for (let i = 1; i < pts.length - 1; i++) ball(pts[i], r * 1.01, matFn(0, true), dyn);
}
const pval = id => (((L || {}).pressures || {})[id] || {}).value;
const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;');
function update() {
  if (!model || !L) return;
  const guide = mode === 'live' ? host.guide : null, st = guide ? guideState(model, L, guide) : makeState(model, L, mode), { res, rawOpen } = flowCalc(model, st), used = new Set();
  clearDyn();
  model.edges.forEach(e => {
    if (!PATH[e.id]) return;
    const base = P3(e.id), dir = res[e.id], open = rawOpen.has(e.id), cls = lineClass(e.id);
    const c = new THREE.Color((cls === 'jmp' && dir ? LINE.low : LINE[cls])[0]), rad = { high: 0.2, low: 0.15, svc: 0.12, jmp: 0.08 }[cls];
    if (dir) {
      used.add(streamOf(e.id, dir));
      const pts = dir < 0 ? base.slice().reverse() : base, plain = new THREE.MeshStandardMaterial({ color: c, roughness: 0.4 });
      drawPipe(pts, cls === 'jmp' ? 0.15 : rad, (len, j) => (j ? plain : flowMat(c, len)));
    } else {
      const mat = new THREE.MeshStandardMaterial({ color: open ? c : new THREE.Color(DARK ? '#6B7884' : '#C3CDD5'), roughness: 0.5, transparent: true, opacity: open ? 0.55 : 0.5 });
      drawPipe(base, open ? rad * 0.8 : rad * 0.6, () => mat);
    }
  });
  junctions().forEach(([x, y]) => ball(V(MX(x), Y0, MZ(y)), 0.23, M.ink, dyn));
  const svc = new THREE.Color(LINE.svc[0]);
  drawPipe(DECOR.ovc, st.ovcOpen ? 0.14 : 0.1, () => new THREE.MeshStandardMaterial({ color: svc, transparent: !st.ovcOpen, opacity: st.ovcOpen ? 1 : 0.55 }));
  const spFlow = !!res['3sp'] && st.mv['3SP-MV-01'];
  drawPipe(DECOR.sp, spFlow ? 0.14 : 0.1, (len, j) => (spFlow && !j ? flowMat(svc, len) : new THREE.MeshStandardMaterial({ color: svc, transparent: !spFlow, opacity: spFlow ? 1 : 0.55 })));
  // device states
  Object.entries(VALVES).forEach(([id, [, , , kind]]) => VOBJ[id].set(kind === 'MV' ? !!st.mv[id] : kind === 'AV' ? !!st.av[id] : false));
  VOBJ['OVC-AV-01'].set(!!st.ovcOpen); VOBJ['3SP-MV-01'].set(!!st.mv['3SP-MV-01']);
  Object.entries(POBJ).forEach(([id, p]) => p.set(!!st.pump[id]));
  ['PS-02', 'PS-03'].forEach(id => { const sw = (L.switches || {})[id] || {}; GOBJ[id].face.material = sw.alarm ? M.alarm : M.ok; });
  // labels
  Object.entries(GOBJ).forEach(([id, o]) => { if (!o.mat) return; const r = (L.pressures || {})[id], v = pval(id), c = gradeColor(r, L) || '#B9C6D0'; o.mat.color.set(c);
    const tag = id.replace('3CL-', '').replace('3SP-PG-01', '3SP').replace('OVC-PG-01', 'OVC');
    label('g:' + id, o.head, 'chip', '<i style="background:' + c + '"></i><span>' + tag + '</span><b style="color:' + (textInk(gradeColor(r, L), DARK) || 'inherit') + '">' + esc(si(v, 'Pa')) + '</b>', 'gauge'); });
  const T = L.temperatures || {}, f = L.fridge || {};
  label('d:DR', DRTOP, 'chip dark', '<span>DILUTION UNIT</span><b>MXC ' + esc(si((T['DRI-MIX-S'] || {}).value, 'K')) + '</b><em>still ' + esc(si((T['DRI-STL-S'] || {}).value, 'K')) + ' · ' + esc(f.major || '—') + '</em>', 'big');
  const tp = pval('3CL-PG-01'), inv = typeof tp === 'number' && tp > 0 ? Math.min(100, tp / tankFull(L) * 100) : 0;
  M.tank.color.set(STEEL).lerp(new THREE.Color(LINE.low[0]), 0.8 * inv / 100);   // gas in the tank: steel when empty, blue when full
  label('d:GT', TANKPOS.clone().add(V(-1.2, 0, 0)), 'chip', '<span>GT-01</span><b>' + inv.toFixed(0) + ' %</b><em>of ' + si(tankFull(L), 'Pa', 0) + '</em>', 'pump');
  label('d:NT', V(MX(TRAP.cx), 2.3, MZ(PATH.nt01[0][1])), 'chip', '<span>NT-01</span><b>LN₂ trap</b>', 'pump');
  Object.entries(POBJ).forEach(([id, p]) => label('p:' + id, p.top, 'chip', '<span>' + id + '</span><b>' + (p.on ? 'running' : 'off') + (id === 'TP-01' && mode === 'live' && turboHz(L) != null ? ' · ' + esc(si(turboHz(L), 'Hz')) : '') + '</b>', 'pump'));
  Object.entries(VOBJ).forEach(([id, v]) => { const k = v.kind, open = k === 'MV' ? st.mv[id] : id === 'OVC-AV-01' ? st.ovcOpen : st.av[id];
    label('v:' + id, v.top, 'chip small', '<span>' + id + '</span><b>' + (k === 'RV' ? 'relief' : open ? 'open' : 'closed') + '</b>', 'dev'); });
  [['av07', 'TANK OUTLET'], ['av06', 'TANK ⇄ COMPRESSOR SIDE'], ['av03', 'BYPASS AROUND CP-01'], ['av08', 'AV-08 → FP INLET'], ['mv06', 'MV-06 → TANK'], ['cond-in', 'CONDENSING LINE'], ['still-in', 'STILL LINE']]
    .forEach(([e, t]) => { const lb = label('s:' + e, midPoint(P3(e)).add(V(0, 0.55, 0)), 'stream', t, 'stream'); lb.hidden = mode === 'live' || !res[e]; });
  // guide step: what is not yet as the step needs it
  todoBoxes.forEach(b => { scene.remove(b); b.geometry.dispose(); b.material.dispose(); }); todoBoxes.length = 0;
  Object.keys(VOBJ).concat(Object.keys(POBJ)).forEach(id => { const t = guide && guide.todo.find(x => x.id === id), top = (VOBJ[id] || POBJ[id]).top;
    if (!t && !labelled.has(id)) return; labelled.add(id);
    const lb = label('t:' + id, top, 'chip todo', '<b>' + esc(t ? t.act : '') + '</b>', 'stream'); lb.hidden = !t;
    const o = t && pickables.find(p => p.userData.key === id); if (o) { const b = new THREE.BoxHelper(o, 0xFA6800); b.material.depthTest = false; b.renderOrder = 11; scene.add(b); todoBoxes.push(b); } });
  if (!EMBED) sideInfo($, model, L, mode, st, res, used);
  $('state').textContent = (f.major || '—') + (f.minor ? ' · ' + f.minor : '');
  const b = $('banner'); b.hidden = mode === 'live'; if (mode !== 'live') b.textContent = 'PROCEDURE PREVIEW · NOT LIVE · ' + PRESETS[mode].ref;
  needsLabels = true;
}

// ---- interaction: pan, zoom, rotate 90°, hover -----------------------------------------------------------
let drag = null;
canvas.addEventListener('contextmenu', e => e.preventDefault());
// collapsed in the dashboard: no pan / zoom / hover; a click opens the panel
canvas.addEventListener('pointerdown', e => { if (collapsed()) return; drag = { x: e.clientX, y: e.clientY, t: view.target.clone() }; canvas.setPointerCapture(e.pointerId); canvas.classList.add('drag'); });
canvas.addEventListener('pointerup', e => {
  // a click (no drag) on a part opens its detail card in the dashboard, like the P&ID; on empty space it clears the selection
  if (drag && !drag.moved && host.embedded && !collapsed()) { const k = hitKey(e), s = keyToSel(k); if (s) selectInHost(s, e); else if (!k && host.sel) selectInHost(null, null, true); }
  drag = null; canvas.classList.remove('drag'); });
canvas.addEventListener('pointermove', e => {
  if (drag && !drag.moved && Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 4) return;
  if (drag) { drag.moved = true; const s = (cam.top - cam.bottom) / stage.clientHeight, right = V(0, 0, 0).setFromMatrixColumn(cam.matrixWorld, 0), up = V(0, 0, 0).setFromMatrixColumn(cam.matrixWorld, 1);
    view.target.copy(drag.t).addScaledVector(right, -(e.clientX - drag.x) * s).addScaledVector(up, (e.clientY - drag.y) * s); userMoved = true; placeCam(); needsLabels = true; $('tip').hidden = true; return; }
  if (collapsed()) { $('tip').hidden = true; return; }
  hover(e);
});
canvas.addEventListener('pointerleave', () => { $('tip').hidden = true; });
canvas.addEventListener('wheel', e => { if (collapsed()) return; e.preventDefault(); userMoved = true; view.zoom = Math.max(0.5, Math.min(4, view.zoom * (1 - e.deltaY * 0.0012))); placeCam(); needsLabels = true; }, { passive: false });
addEventListener('click', () => { if (collapsed()) expandHost(); });
const ray = new THREE.Raycaster(), ndc = new THREE.Vector2();
function hitKey(e) {
  const r = canvas.getBoundingClientRect(); ndc.set((e.clientX - r.left) / r.width * 2 - 1, -(e.clientY - r.top) / r.height * 2 + 1); ray.setFromCamera(ndc, cam);
  const hit = ray.intersectObjects(pickables, true)[0]; let o = hit && hit.object; while (o && !o.userData.key) o = o.parent;
  return o ? o.userData.key : null;
}
// the part selected in the dashboard's device list: blue box around it and its label shown with a blue frame
let selBox = null;
function markSel() {
  if (selBox) { scene.remove(selBox); selBox.geometry.dispose(); selBox.material.dispose(); selBox = null; }
  const o = selKeys(host.sel).map(k => pickables.find(p => p.userData.key === k)).find(Boolean);
  if (o) { selBox = new THREE.BoxHelper(o, DARK ? 0x5C9DFF : 0x0050EF); selBox.material.depthTest = false; selBox.renderOrder = 10; scene.add(selBox); }
  needsLabels = true;
}
function hover(e) {
  const tip = $('tip'), k = hitKey(e);
  if (!k) { tip.hidden = true; return; }
  const st = model && L ? (host.guide && mode === 'live' ? guideState(model, L, host.guide) : makeState(model, L, mode)) : null;
  let state = '';
  if (st && VALVES[k]) state = VALVES[k][3] === 'RV' ? 'relief, normally closed' : ((VALVES[k][3] === 'MV' ? st.mv[k] : st.av[k]) ? 'open' : 'closed') + (MV_NORMAL[k] ? ' · normally ' + (MV_NORMAL[k] === 'N.O.' ? 'open' : 'closed') : '');
  if (st && POBJ[k]) state = st.pump[k] ? 'running' : 'off';
  tip.innerHTML = '<b>' + esc(k) + '</b>' + (state ? ' <span class="m">· ' + state + '</span>' : '') + '<br>' + (k.includes('PG') ? si(pval(k), 'Pa') : esc(DESC[k] || DESC[k.replace('3CL-', '')] || ''));
  tip.hidden = false; tip.style.left = Math.min(innerWidth - 300, e.clientX + 14) + 'px'; tip.style.top = Math.min(innerHeight - 90, e.clientY + 14) + 'px';
}
function setMode(m) { mode = m; markMode($('modes'), mode); const sl = $('modeSel'); if (sl) sl.value = m; update(); }
buildModeButtons($('modes'), mode, setMode);
const sel = $('modeSel'); MODES.filter(Boolean).forEach(([k, t]) => { const o = document.createElement('option'); o.value = k; o.textContent = t; sel.appendChild(o); }); sel.onchange = () => setMode(sel.value);
document.querySelectorAll('[data-rot]').forEach(b => { b.onclick = () => rotate(+b.dataset.rot); });
addEventListener('keydown', e => { if (e.key === 'q' || e.key === 'Q') rotate(-1); if (e.key === 'e' || e.key === 'E') rotate(1); });
document.querySelectorAll('[data-fit]').forEach(b => { b.onclick = () => { view.az = HOME.az; fitView(); }; });
document.querySelectorAll('[data-set]').forEach(b => { b.onclick = () => { $('setPop').hidden = !$('setPop').hidden; }; });
const syncPop = () => { $('optShadows').checked = OPT.shadows; $('optGrid').checked = OPT.grid; $('optLabels').value = OPT.labels; };
[['optShadows', 'shadows'], ['optGrid', 'grid']].forEach(([id, k]) => { $(id).onchange = e => { OPT[k] = e.target.checked; saveOpts(); applyOpts(); }; });
$('optLabels').onchange = e => { OPT.labels = e.target.value; saveOpts(); applyOpts(); };
syncPop();
const keep = Q.get('api'); if (keep && $('to2d')) $('to2d').href = 'flow-2d.html?api=' + encodeURIComponent(keep);

// ---- loop -------------------------------------------------------------------------------------------------
let last = performance.now(), fitted = false;
function frame(now) {
  const dt = Math.min(0.1, (now - last) / 1000); last = now;
  if (rotAnim) rotAnim(now);
  animTex.forEach(t => { t.offset.y -= dt * 1.3; });
  Object.values(POBJ).forEach(p => { if (p.on) p.rotor.rotation[p.rotor.userData.axis] += dt * (p.rotor.userData.axis === 'y' ? 9 : 5); });
  renderer.render(scene, cam); placeLabels(); requestAnimationFrame(frame);
}
// keep the whole circuit in view on resize (panel expand / collapse) until the user pans or zooms
new ResizeObserver(() => { if (!stage.clientWidth) return; if (!fitted || !userMoved) { fitted = true; fitView(); } else { placeCam(); needsLabels = true; } }).observe(stage);
async function poll() { try { L = await (await fetch(url('/api/live'), { cache: 'no-store' })).json(); setDigits(host.prefs, L); labelLive(sel, L); update(); } catch (e) { $('state').textContent = 'gateway unreachable'; } }
buildStatic(); applyOpts(); placeCam(); requestAnimationFrame(frame);
// follow the dashboard: its Settings > Display (digits, 3D shadows / grid / labels) and the panel state
watchHost(h => {
  const was = collapsed(); host = h;
  if (collapsed() !== was) { userMoved = false; $('tip').hidden = true; $('setPop').hidden = true; }
  document.documentElement.classList.toggle('collapsed', collapsed());
  readOpts(h.prefs); syncPop(); setDigits(h.prefs, L); applyOpts(); update(); markSel();
});
fetch(url('/api/flow-model'), { cache: 'no-store' }).then(r => r.json()).then(m => { model = m; poll(); setInterval(poll, 3000); })
  .catch(e => { $('state').textContent = 'flow model unavailable: ' + e.message; });
window.__twin = { setMode, rotate, fitView };
