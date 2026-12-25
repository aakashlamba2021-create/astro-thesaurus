    // ── CANVAS ───────────────────────────────────────────────────
    // One canvas fills the window behind every screen. Each screen moves the system to another place on it.
    var canvas = document.getElementById('sim-canvas'), ctx = canvas.getContext('2d');
    var SPACE = '#04060a', FONT = 'Geologica, "Segoe UI", sans-serif', TAU = 2 * Math.PI;
    var viewW = 0, viewH = 0, viewDpr = 1;     // canvas size in CSS pixels
    var starLayer = document.createElement('canvas');
    function isNarrow() { return viewW <= 760; }

    function resizeCanvas() {
      var w = document.getElementById('canvas-wrap');
      if (!w.offsetWidth) return;
      viewDpr = Math.min(window.devicePixelRatio || 1, 2);
      viewW = w.offsetWidth; viewH = w.offsetHeight;
      var width = Math.round(viewW * viewDpr), height = Math.round(viewH * viewDpr);
      if (canvas.width !== width || canvas.height !== height || !starLayer.painted) {
        canvas.width = width; canvas.height = height;
        drawStars();
      }
      ctx.setTransform(viewDpr, 0, 0, viewDpr, 0, 0);
      if (mode3D) resize3D();
      moveStage(true);
    }

    // Paint the current moment again, for example after a display setting changed
    function redraw() {
      drawBackground();
      if (currentView === 'ask' && figure) drawFigure();
      else if (currentView === 'build') drawBuild();
      else if (simState.lastFrame) drawFrame(simState.currentBodies);
      else if (currentView === 'sim') drawPortrait({ name: 'Saturn', type: 'planet', radius: 12, color: '#e6ce97' }, null);
    }

    function is3D() { return mode3D && currentView === 'sim'; }
    function refreshView() { if (is3D()) sync3DBodies(simState.currentBodies); else redraw(); }

    // Stars and the haze of the Milky Way, painted once per window size. They are decoration, not a sky map
    function drawStars() {
      var W = starLayer.width = canvas.width, H = starLayer.height = canvas.height, c = starLayer.getContext('2d'), seed = 99, L = Math.max(W, H);
      var random = function () { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
      var small = document.createElement('canvas'), w = small.width = Math.ceil(W / (6 * viewDpr)), h = small.height = Math.ceil(H / (6 * viewDpr)), long = Math.max(w, h);
      var image = small.getContext('2d').createImageData(w, h), p = image.data;
      for (var j = 0; j < h; j++) {
        for (var i = 0; i < w; i++) {
          var x = i / long, y = j / long, d = y - 0.1 - 0.42 * x, n = fbm(x * 5, y * 5, 2, 5), dust = fbm(x * 9 + 20, y * 9, 6, 5), k = (j * w + i) * 4;
          var v = 0.72 * Math.exp(-d * d * 34) * (0.25 + 1.1 * n) * (1 - 0.85 * smoothStep(0.44, 0.66, dust) * Math.exp(-d * d * 160)), hue = smoothStep(-0.12, 0.12, d + (n - 0.5) * 0.3);
          p[k] = 4 + v * mixed(84, 34, hue); p[k + 1] = 6 + v * mixed(60, 58, hue); p[k + 2] = 11 + v * mixed(46, 78, hue) + 5 * n; p[k + 3] = 255;
        }
      }
      small.getContext('2d').putImageData(image, 0, 0);
      c.imageSmoothingQuality = 'high'; c.drawImage(small, 0, 0, W, H);
      for (var s = 0, count = W * H / (820 * viewDpr * viewDpr); s < count; s++) {
        var sx = random() * W, sy = random() * H, bright = Math.pow(random(), 14), tint = random(), r = (0.32 + bright * 1.1) * viewDpr;
        if (random() < 0.5) sy = (0.1 + 0.42 * sx / L + (random() + random() + random() - 1.5) * 0.22) * L;
        c.globalAlpha = Math.min(1, 0.16 + 0.5 * random() * random() + bright * 0.5);
        c.fillStyle = tint < 0.2 ? '#ffd9b0' : tint < 0.5 ? '#c9dcff' : '#ffffff';
        c.beginPath(); c.arc(sx, sy, r, 0, TAU); c.fill();
      }
      c.globalAlpha = 1; starLayer.painted = true;
    }

    function drawBackground() {
      ctx.fillStyle = SPACE;
      ctx.fillRect(0, 0, viewW, viewH);
      ctx.globalAlpha = currentView === 'sim' ? 1 : 0.42;         // calmer behind text
      if (starLayer.width) ctx.drawImage(starLayer, 0, 0, viewW, viewH);
      ctx.globalAlpha = 1;
    }

    // ── SCREENS ──────────────────────────────────────────────────
    // sim: Explore. charts and plot: Analyse. build: the custom system. ask: the assistant
    var NAV_OF = { sim: 'nav-sim', charts: 'nav-charts', plot: 'nav-charts', build: 'btn-editor', ask: 'nav-chat' };
    function setView(v) {
      var before = currentView;
      currentView = v;
      document.body.dataset.view = v;
      ['nav-sim', 'nav-charts', 'btn-editor', 'nav-chat'].forEach(function (id) {
        document.getElementById(id).setAttribute('aria-current', id === NAV_OF[v]);
      });
      closeMenus();
      showDock(dockTab);
      canvas.style.display = is3D() ? 'none' : '';
      if (v === 'charts') drawCharts();
      if (v === 'build') drawPreview();
      else showAccent();
      moveStage(before === v);
    }

    // ── STAGE: where the system stands in the window ─────────────
    // reach: pixels from the centre to the largest distance; pitch: height of the eye above the plane of the
    // view (a quarter turn is straight from above); depth: strength of the perspective
    var stage = { x: 400, y: 300, reach: 250, pitch: Math.PI / 2, depth: 0 };
    var look = { tilted: true, yaw: 0, pitch: 0.42, zoom: 1, turned: false };

    function stageTarget() {
      var rail = isNarrow() ? 0 : 84, w = viewW - rail, narrow = isNarrow(), short = viewW <= 1240;
      if (currentView === 'charts' || currentView === 'plot') return { x: viewW - 195, y: 150, reach: short ? 0 : 150, pitch: 0.5, depth: 0.25 };
      if (currentView === 'ask') {
        return narrow ? { x: viewW / 2, y: 125, reach: 105, pitch: 1.05, depth: 0.12 }
          : { x: rail + w * 0.735, y: viewH / 2, reach: Math.min(w * 0.235, viewH * 0.42), pitch: 1.02, depth: 0.12 };
      }
      if (currentView === 'build') {
        var panel = Math.min(440, viewW * 0.46);
        return narrow ? { x: viewW / 2, y: 145, reach: viewW * 0.42, pitch: 0.72, depth: 0.2 }
          : { x: rail + panel + (w - panel) / 2, y: viewH / 2, reach: Math.min((w - panel) * 0.44, viewH * 0.55), pitch: 0.72, depth: 0.2 };
      }
      if (!look.tilted) {
        return narrow ? { x: viewW / 2, y: viewH * 0.38, reach: viewW * 0.42, pitch: Math.PI / 2, depth: 0 }
          : { x: rail + w * 0.36, y: viewH * 0.44, reach: Math.min(w * 0.34, viewH * 0.36), pitch: Math.PI / 2, depth: 0 };
      }
      return narrow ? { x: viewW / 2, y: viewH * 0.36, reach: viewW * 0.46, pitch: look.pitch, depth: 0.3 }
        : { x: rail + w * 0.36, y: viewH * 0.44, reach: Math.min(w * 0.375, viewH * 0.64), pitch: look.pitch, depth: 0.3 };
    }

    // now: jump to the new place instead of gliding there
    var stageMoving = false;
    function moveStage(now) {
      if (now || REDUCED_MOTION) { Object.assign(stage, stageTarget()); refreshView(); return; }
      if (stageMoving) return;
      stageMoving = true;
      var last = performance.now(), step = function (time) {
        var goal = stageTarget(), share = 1 - Math.exp(-Math.min(50, Math.max(0, time - last)) / 130), left = 0;
        last = time;
        Object.keys(goal).forEach(function (key) {
          stage[key] += (goal[key] - stage[key]) * share;
          left = Math.max(left, Math.abs(goal[key] - stage[key]) * (key === 'pitch' || key === 'depth' ? 300 : 1));
        });
        if (left < 0.5) { Object.assign(stage, goal); stageMoving = false; }
        if (!is3D()) redraw();
        if (stageMoving) requestAnimationFrame(step);
      };
      requestAnimationFrame(step);
    }

