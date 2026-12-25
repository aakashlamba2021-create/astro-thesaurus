// Planet pictures and the space view, drawn in code: no pictures are downloaded and no library is used.
const TAU = Math.PI * 2, lerp = (a, b, t) => a + (b - a) * t, clamp = (v, a = 0, b = 1) => v < a ? a : v > b ? b : v;
const smooth = (a, b, v) => { v = clamp((v - a) / (b - a)); return v * v * (3 - 2 * v); };
const hex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));

// ---- Noise on the sphere, so textures have no seam ----
const PERM = new Uint8Array(512), RAND = new Float32Array(256);
{ let s = 7; const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647;
  const p = [...Array(256).keys()]; for (let i = 255; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [p[i], p[j]] = [p[j], p[i]]; }
  for (let i = 0; i < 512; i++) PERM[i] = p[i & 255]; for (let i = 0; i < 256; i++) RAND[i] = rnd(); }
function noise(x, y, z) {
  const X = Math.floor(x), Y = Math.floor(y), Z = Math.floor(z); x -= X; y -= Y; z -= Z;
  const u = x * x * (3 - 2 * x), v = y * y * (3 - 2 * y), w = z * z * (3 - 2 * z), xi = X & 255, yi = Y & 255, zi = Z & 255;
  const a = PERM[xi] + yi, b = PERM[(xi + 1) & 255] + yi, h = (k, q) => RAND[PERM[(PERM[k & 511] + q) & 511]];
  return lerp(lerp(lerp(h(a, zi), h(b, zi), u), lerp(h(a + 1, zi), h(b + 1, zi), u), v), lerp(lerp(h(a, zi + 1), h(b, zi + 1), u), lerp(h(a + 1, zi + 1), h(b + 1, zi + 1), u), v), w);
}
function fbm(x, y, z, n = 5) { let s = 0, a = .5; for (let i = 0; i < n; i++) { s += a * noise(x, y, z); x = x * 2.03 + 11; y = y * 2.03 + 5; z = z * 2.03 + 3; a *= .5; } return s / (1 - Math.pow(.5, n)); }

function ramp(stops) {            // [[position, colour], ...] as a fast lookup
  const t = new Float32Array(1024 * 3); stops = stops.map(s => [s[0], hex(s[1])]);
  for (let i = 0; i < 1024; i++) { const v = i / 1023; let k = 0; while (k < stops.length - 2 && v > stops[k + 1][0]) k++;
    const a = stops[k], b = stops[k + 1], f = smooth(a[0], b[0], v); for (let c = 0; c < 3; c++) t[i * 3 + c] = lerp(a[1][c], b[1][c], f); }
  return (v, out, m = 1) => { const i = (clamp(v) * 1023 | 0) * 3; out[0] = t[i] * m; out[1] = t[i + 1] * m; out[2] = t[i + 2] * m; };
}
const mix = (o, c, f) => { for (let k = 0; k < 3; k++) o[k] = lerp(o[k], c[k], f); };

const CRATERS = [...Array(260)].map((_, i) => { const z = RAND[i % 256] * 2 - 1, a = RAND[(i * 7 + 31) % 256] * TAU, q = Math.sqrt(1 - z * z), r = .018 + .11 * Math.pow(RAND[(i * 13 + 5) % 256], 5); return [q * Math.cos(a), q * Math.sin(a), z, r]; });
const JUP = ramp([[0, '#6f665f'], [.12, '#8f8274'], [.2, '#b7a489'], [.255, '#8d6a4d'], [.3, '#d8c6a4'], [.345, '#efe2c8'], [.375, '#b9774a'], [.42, '#8f4f2e'], [.455, '#c98d5c'], [.48, '#f2e6cd'], [.53, '#f7eedb'], [.56, '#d6a878'], [.585, '#a35f39'], [.635, '#8a4a2b'], [.665, '#d9b78c'], [.71, '#eee0c4'], [.75, '#b79a78'], [.79, '#d2bf9f'], [.86, '#998a78'], [1, '#6a645f']]);
const SAT = ramp([[0, '#8d8a78'], [.15, '#b3a37c'], [.28, '#d3bd8a'], [.36, '#c4a870'], [.44, '#e4cf9c'], [.5, '#f3e3b8'], [.57, '#dcc48d'], [.66, '#cdb27a'], [.76, '#d9c493'], [.88, '#aea27f'], [1, '#807f73']]);
const MARS = ramp([[0, '#3d2119'], [.3, '#6f3a24'], [.48, '#a9562f'], [.62, '#cb7543'], [.8, '#e09a66'], [1, '#f0bd8c']]);
const MERC = ramp([[0, '#3a3431'], [.4, '#746a62'], [.7, '#a3978b'], [1, '#d8cdc0']]);
const VEN = ramp([[0, '#9c7440'], [.35, '#c89f62'], [.6, '#e6c78f'], [1, '#fbeccb']]);
const SUN = ramp([[0, '#c8440a'], [.35, '#f58a1c'], [.6, '#ffc04a'], [1, '#fff3c4']]);
const NEP = ramp([[0, '#16307e'], [.4, '#2c55bd'], [.65, '#4576dc'], [1, '#a9c8ff']]);
const URA = ramp([[0, '#5fa9b4'], [.4, '#86ccd2'], [.7, '#a5e0e2'], [1, '#d2f4f2']]);

const PAINT = {
  Mercury(o, x, y, z) { let v = .34 + .5 * (fbm(x * 3, y * 3, z * 3, 6) - .5) * 1.7 + .12;
    for (const c of CRATERS) { const d = x * c[0] + y * c[1] + z * c[2]; if (d > .985) { const r = Math.sqrt(2 - 2 * d) / c[3]; if (r < 2.4) { v += r < .82 ? -.13 : r < 1.08 ? .2 : .1 * (2.4 - r) / 1.4; } } } MERC(v, o); },
  Venus(o, x, y, z, lat) { const w = fbm(x * 2, y * 2, z * 3, 4) - .5; VEN(.5 + 1.25 * (fbm(x * 1.6 + w * 2.4, y * 1.6 + w * 1.4, z * 5 + w * 3 + Math.abs(lat) * 2, 6) - .5), o); },
  Mars(o, x, y, z, lat) { const w = fbm(x * 2 + 9, y * 2, z * 2, 3) - .5, big = fbm(x * 1.5 + w + 4, y * 1.5 + w, z * 1.9, 6), f = fbm(x * 9, y * 9, z * 9, 5); MARS(.62 + 1.9 * (big - .5) + .55 * (f - .5), o);
    const ice = smooth(1.27, 1.33, Math.abs(lat) + .22 * (f - .5) + (lat > 0 ? .05 : -.03)); mix(o, [240, 236, 230], ice); },
  Jupiter(o, x, y, z, lat, lon) { const w = fbm(x * 3.2, y * 3.2, z * 9, 5) - .5, w2 = fbm(x * 7 + w * 5, y * 7 + w * 5, z * 26, 5) - .5; let v = .5 - lat / Math.PI;
    let dx = (lon - 3.5) / .27, dy = (lat + .385) / .135, r = Math.sqrt(dx * dx + dy * dy); const push = Math.exp(-r * r * .7) * .035 * Math.sign(dy);
    JUP(1 - (v + w * .021 + w2 * .02 + push), o, 1 + w2 * .42);
    if (r < 1.5) { const s = noise(r * 6 + Math.atan2(dy, dx) * .6, r * 3, 1) - .5; mix(o, [244, 230, 204], smooth(1.45, 1.05, r) * .75); mix(o, [186 + s * 46, 84 + s * 40, 52 + s * 26], smooth(1.02, .8, r)); } },
  Saturn(o, x, y, z, lat) { const w = fbm(x * 2, y * 2, z * 12, 4) - .5; SAT(.5 + lat / Math.PI + w * .012, o, 1 + w * .16); },
  Uranus(o, x, y, z, lat) { const w = fbm(x, y, z * 5, 4) - .5; URA(.5 + lat * .28 + w * .16, o); },
  Neptune(o, x, y, z, lat, lon) { const w = fbm(x * 2, y * 2, z * 9, 5) - .5; let v = .48 + w * .75 + .1 * Math.sin(lat * 9); const s = Math.hypot((lon - 3.4) / .26, (lat + .34) / .11); v -= .36 * smooth(1.2, .5, s);
    NEP(v, o); const c = fbm(x * 3, y * 3, z * 30, 4); mix(o, [235, 244, 255], smooth(.66, .8, c) * .75); },
  Sun(o, x, y, z) { const a = fbm(x * 9, y * 9, z * 9, 4), b = fbm(x * 2, y * 2, z * 2, 3); SUN(.55 + 1.2 * (a - .5) + .5 * (b - .5), o); },
};
PAINT.Rock = PAINT.Venus;

let LAND = null;
const texCache = {};
function texture(name, W) {
  const key = name + W; if (texCache[key]) return texCache[key];
  const H = W / 2, d = new Uint8ClampedArray(W * H * 3), o = [0, 0, 0]; let land = null;
  if (name === 'Earth') { const c = document.createElement('canvas'); c.width = W; c.height = H; const g = c.getContext('2d', { willReadFrequently: true }); g.fillStyle = '#fff';
    const X = v => (v / 10 + 180) / 360 * W, Y = v => (90 - v / 10) / 180 * H;
    for (const poly of LAND) { g.beginPath(); for (const shift of [-3600, 0, 3600]) for (const r of poly) { let x = r[0]; for (let i = 0; i < r.length; i += 2) { let d = r[i] - (i ? r[i - 2] : r[0]); if (r[i + 1] > -890) d -= Math.round(d / 3600) * 3600; x += d; g[i ? 'lineTo' : 'moveTo'](X(x + shift), Y(r[i + 1])); } g.closePath(); } g.fill('evenodd'); }   // coasts that cross the date line are drawn on both sides
    land = g.getImageData(0, 0, W, H).data; }
  const paint = PAINT[name];
  for (let j = 0; j < H; j++) { const lat = Math.PI * (.5 - (j + .5) / H), cz = Math.cos(lat), z = Math.sin(lat);
    for (let i = 0; i < W; i++) { const lon = TAU * (i + .5) / W, x = cz * Math.cos(lon), y = cz * Math.sin(lon);
      if (land) { const L = land[(j * W + i) * 4 + 3] / 255, f = fbm(x * 5, y * 5, z * 5, 5), A = Math.abs(lat) * 57.3;
        o[0] = 9 + 14 * f; o[1] = 38 + 34 * f; o[2] = 84 + 58 * f;
        if (L > 0) { const dry = smooth(8, 20, A) * smooth(42, 28, A) * smooth(.34, .58, f), cold = smooth(54, 68, A), c = [lerp(44, 70, f), lerp(82, 96, f), lerp(36, 48, f)]; mix(c, [190, 158, 106], dry); mix(c, [128, 122, 104], cold); mix(c, [238, 242, 246], smooth(66, 74, A + (z < 0 ? 6 : 0))); mix(o, c, L); }
        mix(o, [236, 241, 246], smooth(79, 84, A));
        const w = fbm(x * 2 + 3, y * 2, z * 2, 4) - .5, cl = fbm(x * 3.2 + w * 3, y * 3.2 + w * 3, z * 5.5 + w * 2, 6); mix(o, [250, 252, 255], smooth(.52, .7, cl) * .9);
      } else paint(o, x, y, z, lat, lon);
      const k = (j * W + i) * 3; d[k] = o[0]; d[k + 1] = o[1]; d[k + 2] = o[2]; } }
  return texCache[key] = { W, H, d };
}

// ---- A lit globe, pixel by pixel ----
const TILT = { Sun: .12, Mercury: 0, Venus: .05, Earth: .41, Mars: .44, Jupiter: .05, Saturn: .47, Uranus: 1.4, Neptune: .49, Rock: .2 };
const AIR = { Earth: [110, 170, 255], Venus: [255, 225, 165], Mars: [255, 170, 130], Neptune: [110, 150, 255], Uranus: [170, 235, 240], Jupiter: [255, 215, 170], Saturn: [255, 232, 180] };
const maps = {};
function globeMap(R, tilt, lean) {           // where each pixel lies on the globe; kept because it only depends on the size
  const key = R + '|' + tilt + '|' + lean; if (maps[key]) return maps[key];
  const S = Math.ceil(R) * 2 + 4, n = S * S, u = new Float32Array(n), v = new Float32Array(n), nx = new Float32Array(n), ny = new Float32Array(n), nz = new Float32Array(n), a = new Float32Array(n);
  const ct = Math.cos(tilt), st = Math.sin(tilt), cl = Math.cos(lean), sl = Math.sin(lean);
  for (let j = 0; j < S; j++) for (let i = 0; i < S; i++) { const k = j * S + i; let x = (i + .5 - S / 2) / R, y = (j + .5 - S / 2) / R, q = Math.hypot(x, y); a[k] = clamp((1 - q) * R + .5); if (!a[k]) continue;
    if (q > .9995) { x *= .9995 / q; y *= .9995 / q; } const z = Math.sqrt(1 - x * x - y * y); nx[k] = x; ny[k] = y; nz[k] = z;
    const x1 = x * ct + y * st, y1 = -x * st + y * ct, y2 = y1 * cl + z * sl, z2 = -y1 * sl + z * cl;       // tilt of the axis, then lean towards the viewer
    u[k] = Math.atan2(x1, z2) / TAU + 1; v[k] = Math.acos(clamp(y2 * -1, -1, 1)) / Math.PI; }
  return maps[key] = { S, u, v, nx, ny, nz, a };
}
function paintGlobe(cv, name, R, texW, rot, light, lean = .32) {
  R = Math.round(R * 4) / 4; const m = globeMap(R, TILT[name] ?? .1, lean), t = texture(name, texW), S = m.S; if (cv.width !== S) cv.width = cv.height = S;
  const g = cv.getContext('2d'), im = cv._im && cv._im.width === S ? cv._im : (cv._im = g.createImageData(S, S)), p = im.data, D = t.d, W = t.W, H = t.H;
  const [lx, ly, lz] = light, sun = name === 'Sun', air = AIR[name] || [255, 255, 255], aAmt = AIR[name] ? .5 : .08; rot = ((rot % 1) + 1) % 1;
  for (let k = 0, q = 0; k < m.a.length; k++, q += 4) { const al = m.a[k]; if (!al) { p[q + 3] = 0; continue; }
    const fu = (m.u[k] + rot) * W, i0 = fu | 0, f = fu - i0, fv = clamp(m.v[k] * H - .5, 0, H - 1.001), j0 = fv | 0, fy = fv - j0, a = (j0 * W + i0 % W) * 3, b = (j0 * W + (i0 + 1) % W) * 3, W3 = W * 3;
    const nz = m.nz[k], w00 = (1 - f) * (1 - fy), w10 = f * (1 - fy), w01 = (1 - f) * fy, w11 = f * fy; let s, rim = 0;
    if (sun) s = .72 + .42 * nz; else { const d = m.nx[k] * lx + m.ny[k] * ly + nz * lz, lit = clamp((d + .06) / 1.02); s = .018 + 1.16 * Math.pow(lit, .82) * (.62 + .38 * nz); rim = Math.pow(1 - nz, 3) * smooth(-.18, .6, d) * aAmt; }
    for (let c = 0; c < 3; c++) p[q + c] = (D[a + c] * w00 + D[b + c] * w10 + D[a + W3 + c] * w01 + D[b + W3 + c] * w11) * s + air[c] * rim;
    p[q + 3] = al * 255; }
  g.putImageData(im, 0, 0);
}
// Saturn's rings, in units of the planet's radius: C, B, Cassini gap, A
function rings(g, cx, cy, R, front, tilt = .47, open = .3, dim = 1) {
  g.save(); g.translate(cx, cy); g.rotate(-tilt * .55); g.scale(1, open); g.beginPath(); g.rect(-R * 3, front ? 0 : -R * 9, R * 6, R * 9); g.clip();
  const band = (a, b, col, al) => { g.beginPath(); g.arc(0, 0, R * (a + b) / 2, 0, TAU); g.lineWidth = R * (b - a); g.strokeStyle = `rgba(${col},${al * dim})`; g.stroke(); };
  if (R < 40) { band(1.25, 1.5, '190,170,130', .35); band(1.53, 1.94, '236,214,166', .85); band(2.03, 2.26, '205,186,146', .6); }
  else for (let i = 0; i < 96; i++) { const r = 1.24 + i / 96 * 1.03, n = noise(r * 38, 1, 2), al = r < 1.52 ? .1 + .22 * n : r < 1.95 ? .55 + .45 * n : r < 2.03 ? .03 : r > 2.21 && r < 2.225 ? .05 : .36 + .26 * n; band(r, r + 1.03 / 96 + .0015, r < 1.52 ? '176,158,126' : `${222 + 24 * n | 0},${200 + 24 * n | 0},${154 + 24 * n | 0}`, al); }
  g.restore();
}

// ---- The sky behind everything: painted once per window size. Decorative, not a star map ----
function paintSky(cv, W, H) {
  cv.width = W; cv.height = H; const g = cv.getContext('2d'); g.fillStyle = '#04060a'; g.fillRect(0, 0, W, H);
  const w = Math.ceil(W / 5), h = Math.ceil(H / 5), c = document.createElement('canvas'); c.width = w; c.height = h; const q = c.getContext('2d'), im = q.createImageData(w, h), p = im.data, L = Math.max(w, h);
  const band = (x, y) => (y / L - .1 - .42 * (x / L)) ;
  for (let j = 0; j < h; j++) for (let i = 0; i < w; i++) { const d = band(i, j), x = i / L, y = j / L, n = fbm(x * 5, y * 5, 2, 6), dust = fbm(x * 9 + 20, y * 9, 6, 6), glow = Math.exp(-d * d * 34) * (.25 + 1.1 * n), lane = smooth(.44, .66, dust) * Math.exp(-d * d * 160), v = glow * (1 - .85 * lane) * .72, k = (j * w + i) * 4;
    const hue = smooth(-.12, .12, d + (n - .5) * .3); p[k] = 4 + v * lerp(84, 34, hue); p[k + 1] = 6 + v * lerp(60, 58, hue); p[k + 2] = 11 + v * lerp(46, 78, hue) + 5 * n; p[k + 3] = 255; }
  q.putImageData(im, 0, 0); g.imageSmoothingQuality = 'high'; g.drawImage(c, 0, 0, W, H);
  let s = 99; const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647, N = W * H / 820;
  for (let i = 0; i < N; i++) { let x = rnd() * W, y = rnd() * H; if (rnd() < .5) { const u = rnd() * 1.2 - .1; x = u * W; y = (.1 + .42 * x / Math.max(W, H) + (rnd() + rnd() + rnd() - 1.5) * .22) * Math.max(W, H); }
    const m = Math.pow(rnd(), 14), r = .32 + m * 1.1, t = rnd(); g.globalAlpha = .16 + .5 * rnd() * rnd() + m * .5; g.fillStyle = t < .2 ? '#ffd9b0' : t < .5 ? '#c9dcff' : '#ffffff'; g.beginPath(); g.arc(x, y, r, 0, TAU); g.fill();
    if (m > .86) { const q2 = g.createRadialGradient(x, y, 0, x, y, 7 * m); q2.addColorStop(0, 'rgba(210,225,255,.28)'); q2.addColorStop(1, 'rgba(210,225,255,0)'); g.globalAlpha = 1; g.fillStyle = q2; g.fillRect(x - 10, y - 10, 20, 20); } }
  g.globalAlpha = 1;
}
