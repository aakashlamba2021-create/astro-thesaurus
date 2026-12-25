    // ================================================================
    // PLANETS DRAWN IN CODE
    // No pictures are downloaded. A surface is a map of colours (longitude by latitude) painted from noise; Earth
    // uses real coastlines. globe() then lights it pixel by pixel. All of it is decoration: sizes and surfaces
    // are not to scale and never touch the data.
    // ================================================================
    function mixed(a, b, t) { return a + (b - a) * t; }
    function clamp01(v) { return v < 0 ? 0 : v > 1 ? 1 : v; }
    function smoothStep(a, b, v) { v = clamp01((v - a) / (b - a)); return v * v * (3 - 2 * v); }

    var NOISE_ORDER = new Uint8Array(512), NOISE_VALUE = new Float32Array(256);
    (function () {
      var seed = 7, random = function () { seed = (seed * 16807) % 2147483647; return seed / 2147483647; }, order = [], i;
      for (i = 0; i < 256; i++) order.push(i);
      for (i = 255; i > 0; i--) { var j = Math.floor(random() * (i + 1)), keep = order[i]; order[i] = order[j]; order[j] = keep; }
      for (i = 0; i < 512; i++) NOISE_ORDER[i] = order[i & 255];
      for (i = 0; i < 256; i++) NOISE_VALUE[i] = random();
    })();

    // Smooth noise in space, so a surface has no seam
    function noise(x, y, z) {
      var X = Math.floor(x), Y = Math.floor(y), Z = Math.floor(z); x -= X; y -= Y; z -= Z;
      var u = x * x * (3 - 2 * x), v = y * y * (3 - 2 * y), w = z * z * (3 - 2 * z), O = NOISE_ORDER, N = NOISE_VALUE;
      X &= 255; Y &= 255; Z &= 255;
      var a = O[X] + Y, b = O[(X + 1) & 255] + Y, aa = O[a & 511] + Z, ab = O[(a + 1) & 511] + Z, ba = O[b & 511] + Z, bb = O[(b + 1) & 511] + Z;
      var low = mixed(mixed(N[O[aa & 511]], N[O[ba & 511]], u), mixed(N[O[ab & 511]], N[O[bb & 511]], u), v);
      var high = mixed(mixed(N[O[(aa + 1) & 511]], N[O[(ba + 1) & 511]], u), mixed(N[O[(ab + 1) & 511]], N[O[(bb + 1) & 511]], u), v);
      return mixed(low, high, w);
    }
    function fbm(x, y, z, layers) {
      var sum = 0, size = 0.5, total = 0;
      for (var i = 0; i < layers; i++) { sum += size * noise(x, y, z); total += size; x = x * 2.03 + 11; y = y * 2.03 + 5; z = z * 2.03 + 3; size *= 0.5; }
      return sum / total;
    }

    function rgbOf(color) { return hexRgb(color).split(',').map(Number); }
    // [[place 0..1, colour], ...] -> function (place, out, brightness)
    function ramp(stops) {
      var table = new Float32Array(512 * 3), list = stops.map(function (s) { return [s[0], typeof s[1] === 'string' ? rgbOf(s[1]) : s[1]]; }), k = 0;
      for (var i = 0; i < 512; i++) {
        var v = i / 511; while (k < list.length - 2 && v > list[k + 1][0]) k++;
        for (var c = 0; c < 3; c++) table[i * 3 + c] = mixed(list[k][1][c], list[k + 1][1][c], smoothStep(list[k][0], list[k + 1][0], v));
      }
      return function (v, out, bright) { var at = (clamp01(v) * 511 | 0) * 3, m = bright || 1; out[0] = table[at] * m; out[1] = table[at + 1] * m; out[2] = table[at + 2] * m; };
    }
    function blend(out, color, share) { for (var i = 0; i < 3; i++) out[i] = mixed(out[i], color[i], share); }

    // Coastlines from Natural Earth (public domain), in half degrees: start, then steps as pairs of letters around M
    var COAST = '@COAST@';
    function landMask(W, H) {
      var c = document.createElement('canvas'), g; c.width = W; c.height = H; g = c.getContext('2d', { willReadFrequently: true });
      g.fillStyle = '#fff'; g.beginPath();
      COAST.split(';').forEach(function (ring) {
        var part = ring.split(','), steps = part[2];
        [-720, 0, 720].forEach(function (shift) {               // coasts that cross the date line appear on both sides
          var x = +part[0], y = +part[1], move = function (how) { g[how]((x + shift + 360) / 720 * W, (180 - y) / 360 * H); };
          move('moveTo');
          for (var i = 0; i < steps.length; i += 2) { x += steps.charCodeAt(i) - 77; y += steps.charCodeAt(i + 1) - 77; move('lineTo'); }
          g.closePath();
        });
      });
      g.fill('evenodd');
      return g.getImageData(0, 0, W, H).data;
    }

    // Each returns function (out, x, y, z, latitude, longitude, land) for one point of the surface
    var SURFACES = {
      Sun: function () { return starSurface([255, 178, 66]); },
      Mercury: function () { return rockSurface([150, 138, 126], 0.62); },
      Moon: function () { return rockSurface([158, 157, 155], 0.7); },
      Venus: function () {
        var shade = ramp([[0, '#9c7440'], [0.35, '#c89f62'], [0.6, '#e6c78f'], [1, '#fbeccb']]);
        return function (o, x, y, z, lat) {
          var w = fbm(x * 2, y * 2, z * 3, 4) - 0.5;
          shade(0.5 + 1.25 * (fbm(x * 1.6 + w * 2.4, y * 1.6 + w * 1.4, z * 5 + w * 3 + Math.abs(lat) * 2, 6) - 0.5), o);
        };
      },
      Earth: function () {
        return function (o, x, y, z, lat, lon, land) {
          var f = fbm(x * 5, y * 5, z * 5, 5), deg = Math.abs(lat) * 57.3, w = fbm(x * 2 + 3, y * 2, z * 2, 4) - 0.5;
          o[0] = 9 + 14 * f; o[1] = 38 + 34 * f; o[2] = 84 + 58 * f;
          if (land > 0) {
            var c = [mixed(44, 70, f), mixed(82, 96, f), mixed(36, 48, f)];
            blend(c, [190, 158, 106], smoothStep(8, 20, deg) * smoothStep(42, 28, deg) * smoothStep(0.34, 0.58, f));
            blend(c, [128, 122, 104], smoothStep(54, 68, deg)); blend(c, [238, 242, 246], smoothStep(66, 74, deg + (z < 0 ? 6 : 0)));
            blend(o, c, land);
          }
          blend(o, [236, 241, 246], smoothStep(79, 84, deg));
          blend(o, [250, 252, 255], smoothStep(0.52, 0.7, fbm(x * 3.2 + w * 3, y * 3.2 + w * 3, z * 5.5 + w * 2, 6)) * 0.9);
        };
      },
      Mars: function () {
        var shade = ramp([[0, '#3d2119'], [0.3, '#6f3a24'], [0.48, '#a9562f'], [0.62, '#cb7543'], [0.8, '#e09a66'], [1, '#f0bd8c']]);
        return function (o, x, y, z, lat) {
          var w = fbm(x * 2 + 9, y * 2, z * 2, 3) - 0.5, f = fbm(x * 9, y * 9, z * 9, 5) - 0.5;
          shade(0.62 + 1.9 * (fbm(x * 1.5 + w + 4, y * 1.5 + w, z * 1.9, 6) - 0.5) + 0.55 * f, o);
          blend(o, [240, 236, 230], smoothStep(1.27, 1.33, Math.abs(lat) + 0.22 * f + (lat > 0 ? 0.05 : -0.03)));
        };
      },
      Jupiter: function () {
        var shade = ramp([[0, '#6a645f'], [0.14, '#998a78'], [0.21, '#d2bf9f'], [0.25, '#b79a78'], [0.29, '#eee0c4'], [0.335, '#d9b78c'], [0.365, '#8a4a2b'], [0.415, '#a35f39'],
          [0.44, '#d6a878'], [0.47, '#f7eedb'], [0.52, '#f2e6cd'], [0.545, '#c98d5c'], [0.58, '#8f4f2e'], [0.625, '#b9774a'], [0.655, '#efe2c8'], [0.7, '#d8c6a4'], [0.745, '#8d6a4d'],
          [0.8, '#b7a489'], [0.88, '#8f8274'], [1, '#6f665f']]);
        return function (o, x, y, z, lat, lon) {
          var w = fbm(x * 3.2, y * 3.2, z * 9, 5) - 0.5, w2 = fbm(x * 7 + w * 5, y * 7 + w * 5, z * 26, 5) - 0.5;
          var dx = (lon - 3.5) / 0.27, dy = (lat + 0.385) / 0.135, r = Math.sqrt(dx * dx + dy * dy);       // the Great Red Spot
          shade(0.5 - lat / Math.PI + w * 0.021 + w2 * 0.02 + Math.exp(-r * r * 0.7) * 0.035 * (dy < 0 ? -1 : 1), o, 1 + w2 * 0.42);
          if (r < 1.5) {
            var s = noise(r * 6 + Math.atan2(dy, dx) * 0.6, r * 3, 1) - 0.5;
            blend(o, [244, 230, 204], smoothStep(1.45, 1.05, r) * 0.75); blend(o, [186 + s * 46, 84 + s * 40, 52 + s * 26], smoothStep(1.02, 0.8, r));
          }
        };
      },
      Saturn: function () {
        var shade = ramp([[0, '#8d8a78'], [0.15, '#b3a37c'], [0.28, '#d3bd8a'], [0.36, '#c4a870'], [0.44, '#e4cf9c'], [0.5, '#f3e3b8'], [0.57, '#dcc48d'], [0.66, '#cdb27a'], [0.76, '#d9c493'], [0.88, '#aea27f'], [1, '#807f73']]);
        return function (o, x, y, z, lat) { var w = fbm(x * 2, y * 2, z * 12, 4) - 0.5; shade(0.5 + lat / Math.PI + w * 0.012, o, 1 + w * 0.16); };
      },
      Uranus: function () {
        var shade = ramp([[0, '#5fa9b4'], [0.4, '#86ccd2'], [0.7, '#a5e0e2'], [1, '#d2f4f2']]);
        return function (o, x, y, z, lat) { shade(0.5 + lat * 0.28 + (fbm(x, y, z * 5, 4) - 0.5) * 0.16, o); };
      },
      Neptune: function () {
        var shade = ramp([[0, '#16307e'], [0.4, '#2c55bd'], [0.65, '#4576dc'], [1, '#a9c8ff']]);
        return function (o, x, y, z, lat, lon) {
          var spot = Math.hypot((lon - 3.4) / 0.26, (lat + 0.34) / 0.11);
          shade(0.48 + (fbm(x * 2, y * 2, z * 9, 5) - 0.5) * 0.75 + 0.1 * Math.sin(lat * 9) - 0.36 * smoothStep(1.2, 0.5, spot), o);
          blend(o, [235, 244, 255], smoothStep(0.66, 0.8, fbm(x * 3, y * 3, z * 30, 4)) * 0.75);
        };
      },
    };

    function tinted(rgb, amount) {               // below 0 darker, above 0 lighter
      return rgb.map(function (c) { return amount < 0 ? c * (1 + amount) : c + (255 - c) * amount; });
    }
    function starSurface(rgb) {
      var shade = ramp([[0, tinted(rgb, -0.45)], [0.35, tinted(rgb, -0.08)], [0.6, tinted(rgb, 0.3)], [1, tinted(rgb, 0.82)]]);
      return function (o, x, y, z) { shade(0.55 + 1.2 * (fbm(x * 9, y * 9, z * 9, 4) - 0.5) + 0.5 * (fbm(x * 2, y * 2, z * 2, 3) - 0.5), o); };
    }
    function rockSurface(rgb, rough) {
      var shade = ramp([[0, tinted(rgb, -0.7)], [0.4, tinted(rgb, -0.3)], [0.7, tinted(rgb, 0.1)], [1, tinted(rgb, 0.55)]]), craters = [];
      for (var i = 0; i < 200; i++) {
        var z = NOISE_VALUE[i % 256] * 2 - 1, a = NOISE_VALUE[(i * 7 + 31) % 256] * TAU, q = Math.sqrt(1 - z * z);
        craters.push([q * Math.cos(a), q * Math.sin(a), z, 0.018 + 0.11 * Math.pow(NOISE_VALUE[(i * 13 + 5) % 256], 5)]);
      }
      return function (o, x, y, z) {
        var v = 0.5 + (fbm(x * 3, y * 3, z * 3, 6) - 0.5) * 1.3 * rough;
        for (var i = 0; i < craters.length; i++) {
          var c = craters[i], d = x * c[0] + y * c[1] + z * c[2];
          if (d > 0.985) { var r = Math.sqrt(2 - 2 * d) / c[3]; if (r < 2.4) v += (r < 0.82 ? -0.2 : r < 1.08 ? 0.32 : 0.16 * (2.4 - r) / 1.4) * rough; }
        }
        shade(v, o);
      };
    }
    // Worlds without a known face get one from their own colour, different for every name
    function cloudSurface(rgb, seed) {
      var shade = ramp([[0, tinted(rgb, -0.55)], [0.35, tinted(rgb, -0.15)], [0.6, tinted(rgb, 0.25)], [1, tinted(rgb, 0.75)]]);
      return function (o, x, y, z, lat) {
        var w = fbm(x * 3 + seed, y * 3, z * 9, 5) - 0.5;
        shade(0.52 + 0.3 * Math.sin(lat * (7 + seed % 6) + w * 2.4 + seed) + 0.7 * w, o);
      };
    }
    function worldSurface(rgb, seed) {
      var shade = ramp([[0, tinted(rgb, -0.7)], [0.42, tinted(rgb, -0.3)], [0.55, tinted(rgb, 0.05)], [0.8, tinted(rgb, 0.35)], [1, tinted(rgb, 0.7)]]);
      return function (o, x, y, z) {
        var w = fbm(x * 2 + seed, y * 2, z * 2, 3) - 0.5;
        shade(0.52 + 1.7 * (fbm(x * 1.7 + w + seed, y * 1.7 + w, z * 1.9, 6) - 0.5) + 0.4 * (fbm(x * 9, y * 9, z * 9 + seed, 4) - 0.5), o);
      };
    }

    // Which surface a body has. kind: star, gas, world or rock for worlds without a known face
    function surfaceOf(b) {
      if (Object.prototype.hasOwnProperty.call(SURFACES, b.name)) return { key: b.name, make: SURFACES[b.name] };
      var rgb = rgbOf(bodyColor(b)), seed = String(b.name).split('').reduce(function (n, c) { return (n * 31 + c.charCodeAt(0)) % 977; }, 7) % 97;
      var kind = isBright(b) ? 'star' : b.type === 'planet' ? ((b.radius || 5) >= 9 ? 'gas' : 'world') : 'rock';
      return { key: kind + rgb.join('.') + (kind === 'star' || kind === 'rock' ? '' : '.' + seed), make: function () {
        return kind === 'star' ? starSurface(rgb) : kind === 'gas' ? cloudSurface(rgb, seed) : kind === 'world' ? worldSurface(rgb, seed) : rockSurface(rgb, 0.6);
      } };
    }

    // The colour map of a surface. The small one is painted at once; a large one is painted in short slices, and
    // the small one is returned until it is ready
    var textures = {}, textureQueue = [];
    function texture(surface, W) {
      var id = surface.key + '@' + W, t = textures[id];
      if (!t) {
        var H = W / 2, land = surface.key === 'Earth' ? landMask(W, H) : null;
        t = textures[id] = { W: W, H: H, data: new Uint8ClampedArray(W * H * 3), row: 0, paint: surface.make(), land: land };
        if (W <= 256) while (t.row < H) textureRow(t);
        else { textureQueue.push(t); if (textureQueue.length === 1) setTimeout(textureWork, 0); }
      }
      return t.row >= t.H ? t : texture(surface, 256);
    }
    function textureRow(t) {
      var lat = Math.PI * (0.5 - (t.row + 0.5) / t.H), flat = Math.cos(lat), z = Math.sin(lat), out = [0, 0, 0], at = t.row * t.W;
      for (var i = 0; i < t.W; i++, at++) {
        var lon = TAU * (i + 0.5) / t.W;
        t.paint(out, flat * Math.cos(lon), flat * Math.sin(lon), z, lat, lon, t.land ? t.land[at * 4 + 3] / 255 : 0);
        t.data[at * 3] = out[0]; t.data[at * 3 + 1] = out[1]; t.data[at * 3 + 2] = out[2];
      }
      t.row++;
    }
    function textureWork() {
      var t = textureQueue[0], until = performance.now() + 10;
      while (t.row < t.H && performance.now() < until) textureRow(t);
      if (t.row >= t.H) { textureQueue.shift(); t.land = null; portrait.key = ''; if (!simState.playing) refreshView(); }
      if (textureQueue.length) setTimeout(textureWork, 4);
    }

    var AXIS_TILT = { Sun: 0.12, Mercury: 0, Venus: 0.05, Earth: 0.41, Mars: 0.44, Jupiter: 0.05, Saturn: 0.47, Uranus: 1.4, Neptune: 0.49 };
    var AIR = { Earth: [110, 170, 255], Venus: [255, 225, 165], Mars: [255, 170, 130], Neptune: [110, 150, 255], Uranus: [170, 235, 240], Jupiter: [255, 215, 170], Saturn: [255, 232, 180] };
    var globeMaps = {}, globeMapCount = 0;

    // For every pixel of a globe of R pixels: place on the surface and direction of the surface
    function globeMap(R, tilt, lean, keep) {
      var key = R + '|' + tilt + '|' + lean;
      if (globeMaps[key]) return globeMaps[key];
      var S = R * 2 + 4, n = S * S, m = { S: S, u: new Float32Array(n), v: new Float32Array(n), x: new Float32Array(n), y: new Float32Array(n), z: new Float32Array(n), a: new Float32Array(n) };
      var ct = Math.cos(tilt), st = Math.sin(tilt), cl = Math.cos(lean), sl = Math.sin(lean);
      for (var j = 0; j < S; j++) {
        for (var i = 0; i < S; i++) {
          var k = j * S + i, x = (i + 0.5 - S / 2) / R, y = (j + 0.5 - S / 2) / R, q = Math.hypot(x, y);
          m.a[k] = clamp01((1 - q) * R + 0.5);
          if (!m.a[k]) continue;
          if (q > 0.9995) { x *= 0.9995 / q; y *= 0.9995 / q; }
          var z = Math.sqrt(1 - x * x - y * y), x1 = x * ct + y * st, y1 = -x * st + y * ct, y2 = y1 * cl + z * sl, z2 = -y1 * sl + z * cl;
          m.x[k] = x; m.y[k] = y; m.z[k] = z;
          m.u[k] = Math.atan2(x1, z2) / TAU + 1; m.v[k] = Math.acos(Math.max(-1, Math.min(1, -y2))) / Math.PI;
        }
      }
      if (keep) {
        if (++globeMapCount > 80) { globeMaps = {}; globeMapCount = 1; }     // zooming asks for many sizes
        globeMaps[key] = m;
      }
      return m;
    }

    // Paints a lit globe on its own small canvas. light: unit vector towards the star, or null for a star itself
    function globe(cv, map, t, name, turn, light) {
      var S = map.S, g = cv.getContext('2d');
      if (cv.width !== S || !cv.image) { cv.width = cv.height = S; cv.image = g.createImageData(S, S); }
      var p = cv.image.data, D = t.data, W = t.W, H = t.H, row = W * 3, air = AIR[name] || [255, 255, 255], haze = AIR[name] ? 0.5 : 0.08;
      turn = (turn % 1 + 1) % 1;
      for (var k = 0, q = 0, n = S * S; k < n; k++, q += 4) {
        if (!map.a[k]) { p[q + 3] = 0; continue; }
        var fu = (map.u[k] + turn) * W, i0 = fu | 0, f = fu - i0, fv = map.v[k] * H - 0.5, z = map.z[k], bright, rim = 0;
        fv = fv < 0 ? 0 : fv > H - 1.001 ? H - 1.001 : fv;
        var j0 = fv | 0, fy = fv - j0, a = (j0 * W + i0 % W) * 3, b = (j0 * W + (i0 + 1) % W) * 3, w00 = (1 - f) * (1 - fy), w10 = f * (1 - fy), w01 = (1 - f) * fy, w11 = f * fy;
        if (!light) bright = 0.72 + 0.42 * z;
        else {
          var d = map.x[k] * light[0] + map.y[k] * light[1] + z * light[2], lit = clamp01((d + 0.06) / 1.02);
          bright = 0.02 + 1.16 * Math.pow(lit, 0.82) * (0.62 + 0.38 * z);
          rim = (1 - z) * (1 - z) * (1 - z) * smoothStep(-0.18, 0.6, d) * haze;
        }
        for (var c = 0; c < 3; c++) p[q + c] = (D[a + c] * w00 + D[b + c] * w10 + D[a + row + c] * w01 + D[b + row + c] * w11) * bright + air[c] * rim;
        p[q + 3] = map.a[k] * 255;
      }
      g.putImageData(cv.image, 0, 0);
    }

    // Saturn's rings in radii of the planet: the C ring, B ring, Cassini division and A ring
    function drawRings(g, x, y, R, front) {
      g.save(); g.translate(x, y); g.rotate(-0.26); g.scale(1, 0.3);
      g.beginPath(); g.rect(-R * 3, front ? 0 : -R * 9, R * 6, R * 9); g.clip();
      var band = function (from, to, rgb, strength) {
        g.beginPath(); g.arc(0, 0, R * (from + to) / 2, 0, TAU); g.lineWidth = R * (to - from); g.strokeStyle = 'rgba(' + rgb + ',' + strength + ')'; g.stroke();
      };
      if (R < 40) { band(1.25, 1.5, '190,170,130', 0.35); band(1.53, 1.94, '236,214,166', 0.85); band(2.03, 2.26, '205,186,146', 0.6); }
      else for (var i = 0; i < 96; i++) {
        var r = 1.24 + i / 96 * 1.03, n = noise(r * 38, 1, 2), c = 24 * n | 0;
        band(r, r + 0.0123, r < 1.52 ? '176,158,126' : (222 + c) + ',' + (200 + c) + ',' + (154 + c),
          r < 1.52 ? 0.1 + 0.22 * n : r < 1.95 ? 0.55 + 0.45 * n : r < 2.03 ? 0.03 : 0.36 + 0.26 * n);
      }
      g.restore();
    }

    // Light around a star, with the faint streak a camera would show
    function drawGlow(g, x, y, R, rgb, strength) {
      g.save(); g.globalCompositeOperation = 'lighter';
      [[16, 0.17], [6, 0.3], [2.4, 0.7]].forEach(function (part) {
        var r = R * part[0], a = part[1] * strength, light = g.createRadialGradient(x, y, 0, x, y, r);
        light.addColorStop(0, 'rgba(' + tinted(rgb, 0.3).map(Math.round) + ',' + a + ')'); light.addColorStop(0.25, 'rgba(' + rgb + ',' + a * 0.42 + ')'); light.addColorStop(1, 'rgba(' + rgb + ',0)');
        g.fillStyle = light; g.fillRect(x - r, y - r, 2 * r, 2 * r);
      });
      g.translate(x, y); g.scale(1, 0.012);
      var streak = g.createRadialGradient(0, 0, 0, 0, 0, R * 11);
      streak.addColorStop(0, 'rgba(' + tinted(rgb, 0.5).map(Math.round) + ',' + 0.55 * strength + ')'); streak.addColorStop(1, 'rgba(' + rgb + ',0)');
      g.fillStyle = streak; g.beginPath(); g.arc(0, 0, R * 11, 0, TAU); g.fill();
      g.restore();
    }

    var globeCanvas = {}, spin = 0, SIDE_LIGHT = [-0.6, -0.5, 0.62];
    // One body on g at x, y with radius R in CSS pixels of a canvas with `dpr` device pixels each. key: whose canvas to reuse
    function drawWorld(g, b, x, y, R, dpr, light, key) {
      var size = Math.max(2, Math.round(R * dpr)), surface = surfaceOf(b), cv = globeCanvas[key] || (globeCanvas[key] = document.createElement('canvas'));
      if (b.type === 'blackhole') { drawBlackHole(g, x, y, R, hexRgb(bodyColor(b))); return; }
      globe(cv, globeMap(size, AXIS_TILT[b.name] === undefined ? 0.15 : AXIS_TILT[b.name], 0.32, true), texture(surface, 256), b.name, spin + 0.3, isBright(b) ? null : light);
      var width = cv.width * R / size;
      if (b.name === 'Saturn') drawRings(g, x, y, R, false);
      g.drawImage(cv, x - width / 2, y - width / 2, width, width);
      if (b.name === 'Saturn') drawRings(g, x, y, R, true);
    }

    function drawBlackHole(g, x, y, R, rgb) {
      var glow = g.createRadialGradient(x, y, R * 0.9, x, y, R * 3.2);
      glow.addColorStop(0, 'rgba(255,236,210,0.95)'); glow.addColorStop(0.08, 'rgba(255,205,150,0.6)'); glow.addColorStop(0.3, 'rgba(' + rgb + ',0.32)'); glow.addColorStop(1, 'rgba(' + rgb + ',0)');
      g.fillStyle = glow; g.beginPath(); g.arc(x, y, R * 3.2, 0, TAU); g.fill();
      g.fillStyle = '#000'; g.beginPath(); g.arc(x, y, R, 0, TAU); g.fill();
      g.save(); g.translate(x, y); g.rotate(-0.2); g.scale(1, 0.16);           // the near side of the disc of gas
      g.beginPath(); g.rect(-R * 4, 0, R * 8, R * 22); g.clip();
      g.beginPath(); g.arc(0, 0, R * 2.2, 0, TAU); g.lineWidth = R * 1.1; g.strokeStyle = 'rgba(255,214,170,0.75)'; g.stroke(); g.restore();
    }

    // A small still picture of a body on its own canvas, for lists. height: CSS pixels
    function paintIcon(cv, b, height) {
      var dpr = Math.min(window.devicePixelRatio || 1, 2), wide = b.name === 'Saturn' ? 1.85 : 1, g = cv.getContext('2d');
      cv.width = Math.round(height * wide * dpr); cv.height = Math.round(height * dpr);
      cv.style.width = height * wide + 'px'; cv.style.height = height + 'px';
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      drawWorld(g, b, height * wide / 2, height / 2, height * (b.name === 'Saturn' ? 0.4 : b.type === 'blackhole' ? 0.2 : 0.48), dpr, SIDE_LIGHT, ' icon');
    }

    // ── PORTRAIT: the selected body, large, at the right edge ────
    var portrait = { key: '', map: null, mapKey: '', canvas: document.createElement('canvas'), turned: 0, cost: 0, spin: 0, x: 0, y: 0, R: 0 };
    // Where the surface starts, so that Africa, the Great Red Spot and other landmarks face the viewer
    var FIRST_FACE = { Earth: 0.5, Jupiter: 0.6, Mars: 0.28 };

    function placePortrait(b) {
      var narrow = isNarrow(), ringed = b.name === 'Saturn', base = narrow ? 118 : viewW <= 1240 ? Math.min(210, viewH * 0.3) : Math.min(viewH * 0.37, viewW * 0.235);
      portrait.R = base * (ringed ? 0.62 : b.type === 'blackhole' ? 0.42 : 1);
      portrait.x = narrow ? viewW - 52 : viewW - (viewW <= 1240 ? 70 : 150);
      portrait.y = narrow ? viewH - 330 : viewH * 0.335;
    }

    // from: canvas position of the body in the system; two lines join it to its portrait, like a magnifying glass
    function drawPortrait(b, from) {
      placePortrait(b);
      var x = portrait.x, y = portrait.y, R = portrait.R, rgb = hexRgb(bodyColor(b));
      if (from) {
        var dx = x - from.px, dy = y - from.py, far = Math.hypot(dx, dy), r = from.r + 6, turn = Math.atan2(dy, dx);
        if (far > R + r) {
          var open = Math.PI - Math.acos((R - r) / far), side = function (k) {
            var a = turn + k * open;
            return [from.px + r * Math.cos(a), from.py + r * Math.sin(a), x + R * Math.cos(a), y + R * Math.sin(a)];
          }, a = side(1), c = side(-1), fill = ctx.createLinearGradient(from.px, from.py, x, y);
          fill.addColorStop(0, 'rgba(' + rgb + ',0.19)'); fill.addColorStop(0.75, 'rgba(' + rgb + ',0.03)'); fill.addColorStop(1, 'rgba(' + rgb + ',0)');
          ctx.fillStyle = fill; ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(a[2], a[3]); ctx.lineTo(c[2], c[3]); ctx.lineTo(c[0], c[1]); ctx.fill();
          ctx.strokeStyle = 'rgba(' + rgb + ',0.5)'; ctx.lineWidth = 1;
          [a, c].forEach(function (l) { ctx.beginPath(); ctx.moveTo(l[0], l[1]); ctx.lineTo(l[2], l[3]); ctx.stroke(); });
        }
      }
      if (b.type === 'blackhole') { drawBlackHole(ctx, x, y, R, rgb); return; }
      var size = Math.min(420, Math.round(R * viewDpr)), tilt = AXIS_TILT[b.name] === undefined ? 0.15 : AXIS_TILT[b.name], lean = b.name === 'Saturn' ? 0.3 : 0.2;
      var surface = surfaceOf(b), now = performance.now(), key = [surface.key, size, tilt].join('|'), mapKey = [size, tilt, lean].join('|');
      if (isBright(b)) drawGlow(ctx, x, y, R * 0.42, rgbOf(bodyColor(b)), 0.55);
      // It turns slowly while the simulation runs, unless that would cost this computer too much
      var turning = simState.playing && !REDUCED_MOTION && portrait.cost < 16 && now - portrait.turned > 125;
      if (portrait.key !== key || turning) {
        if (portrait.mapKey !== mapKey) { portrait.map = globeMap(size, tilt, lean, false); portrait.mapKey = mapKey; }
        if (portrait.key === key) portrait.spin += 0.0007;
        globe(portrait.canvas, portrait.map, texture(surface, isNarrow() ? 1024 : 1536), b.name, (FIRST_FACE[b.name] || 0.1) + portrait.spin, isBright(b) ? null : [-0.722, -0.622, 0.301]);
        var cost = performance.now() - now;
        portrait.cost = portrait.key === key ? portrait.cost * 0.7 + cost * 0.3 : 0;
        portrait.key = key; portrait.turned = now;
      }
      var width = portrait.canvas.width * R / size;
      if (b.name === 'Saturn') drawRings(ctx, x, y, R, false);
      ctx.drawImage(portrait.canvas, x - width / 2, y - width / 2, width, width);
      if (b.name === 'Saturn') drawRings(ctx, x, y, R, true);
    }

