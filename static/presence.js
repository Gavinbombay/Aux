/* AUX Presence - Astra hero2. Voxel face + short impulses. PIN-OS: orbWrap, impulse, phase. */
(() => {
  "use strict";

  const C = {
    ink: [10, 8, 20],
    purple: [168, 131, 255],
    purpleD: [92, 64, 168],
    teal: [115, 231, 211],
    paper: [244, 240, 255],
    blush: [232, 160, 200],
    warm: [255, 183, 203],
    gold: [255, 220, 120],
  };

  const MASK = {
    smile: ["........", ".##..##.", ".##..##.", "........", "........", ".#....#.", "..####..", "........"],
    think: ["........", ".##..##.", ".#....#.", "........", "........", "...###..", "..#.....", "........"],
    wow: ["........", ".##..##.", ".##..##.", "........", "...##...", "..#..#..", "...##...", "........"],
    angry: ["#......#", ".#....#.", ".##..##.", "........", "........", "..####..", ".#....#.", "........"],
    sleep: ["........", "........", ".##..##.", "........", "........", "...##...", "........", "........"],
    sparkle: ["..#...#.", ".###.###", "..#...#.", "........", ".#....#.", ".#....#.", "..####..", "........"],
  };

  const PHASE_FACE = {
    idle: "smile",
    thinking: "think",
    acting: "wow",
    blocked: "angry",
    success: "sparkle",
    sleep: "sleep",
  };

  function rgba(rgb, a) {
    return "rgba(" + rgb[0] + "," + rgb[1] + "," + rgb[2] + "," + a + ")";
  }

  window.createAuxPresence = function createAuxPresence(canvas, wrap) {
    const reducedMq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const ctx = canvas.getContext("2d");
    let phase = "idle";
    let expression = "smile";
    let override = null;
    let overrideUntil = 0;
    let awake = 0.22;
    let awakeTarget = 0.22;
    let bits = [];
    let major = null;
    let blinkUntil = 0;
    let nextBlink = performance.now() + 2800;
    let raf = 0;
    let lastT = 0;
    const GRID = 24;
    const BODY = 20;

    function reduced() {
      return reducedMq.matches;
    }

    function measureCss() {
      const box = wrap.getBoundingClientRect();
      const w = Math.round(box.width);
      if (w < 8) return 0;
      return w;
    }

    function fit() {
      const css = measureCss();
      if (!css) return 0;
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const px = Math.max(1, Math.round(css * dpr));
      if (canvas.width !== px || canvas.height !== px) {
        canvas.width = px;
        canvas.height = px;
        ctx.imageSmoothingEnabled = false;
      }
      return css;
    }

    function cap() {
      const wide = window.matchMedia("(min-width: 900px)").matches;
      return wide ? 96 : 48;
    }

    function spawn(kind, now) {
      if (reduced()) return;
      const wide = window.matchMedia("(min-width: 900px)").matches;
      const life = { spark: 320, burst: 520, whirl: 900, boom: 700, flinch: 240 }[kind] || 520;
      const n =
        kind === "spark"
          ? 6
          : kind === "burst"
            ? wide
              ? 28
              : 16
            : kind === "whirl"
              ? wide
                ? 40
                : 24
              : kind === "boom"
                ? wide
                  ? 56
                  : 32
                : wide
                  ? 8
                  : 6;
      if (kind !== "spark") {
        bits = bits.filter((b) => b.kind === "spark");
        major = { kind, until: now + life };
      }
      for (let i = 0; i < n; i++) {
        const a = (Math.PI * 2 * i) / n + Math.random() * 0.18;
        bits.push({
          kind,
          t: now,
          life,
          a,
          r: kind === "spark" ? 3.2 : 2.4 + Math.random() * 1.6,
          spin: 0.07 + Math.random() * 0.05,
          col: kind === "flinch" ? C.warm : kind === "whirl" ? C.gold : kind === "boom" ? C.teal : C.purple,
        });
      }
      const max = cap();
      if (bits.length > max) bits.splice(0, bits.length - max);
    }

    function impulse({ type } = {}) {
      const now = performance.now();
      const t = type || "";
      if (t === "spark") spawn("spark", now);
      else if (t === "burst") spawn("burst", now);
      else if (t === "whirl" || t === "tornado") spawn("whirl", now);
      else if (t === "boom" || t === "explode" || t === "ignite") spawn("boom", now);
      else if (t === "flinch") {
        spawn("flinch", now);
        override = "angry";
        overrideUntil = now + 240;
      } else if (t === "sleep") {
        bits = [];
        major = null;
        phase = "sleep";
        expression = "sleep";
        override = null;
        awakeTarget = 0.16;
      }
    }

    function setPhase(p) {
      const next = PHASE_FACE[p] ? p : "idle";
      phase = next;
      expression = PHASE_FACE[next];
      if (next === "thinking") awakeTarget = 0.5;
      else if (next === "acting") awakeTarget = 0.62;
      else if (next === "success") awakeTarget = 0.58;
      else if (next === "sleep") awakeTarget = 0.16;
      else if (next === "idle") awakeTarget = 0.24;
      if (next === "blocked") {
        override = "angry";
        overrideUntil = performance.now() + 240;
      }
    }

    function setAwakeTarget(n) {
      if (!Number.isFinite(n)) return;
      awakeTarget = Math.max(0.12, Math.min(0.7, n));
    }

    function cancelEffects() {
      bits = [];
      major = null;
      override = null;
      overrideUntil = 0;
    }

    function snapshot() {
      return {
        phase,
        expression: override && performance.now() < overrideUntil ? override : expression,
        particleCount: bits.length,
        majorEffectCount: major ? 1 : 0,
        reducedMotion: reduced(),
        running: !!raf,
        cssSize: measureCss(),
      };
    }

    function drawFace(cell, cx, cy, now) {
      let face = expression;
      if (override && now < overrideUntil) face = override;
      else if (override && now >= overrideUntil) {
        override = null;
        if (phase === "blocked") face = "think";
      }
      const mask = MASK[face] || MASK.smile;
      const blinking = blinkUntil > now && face !== "sleep";
      const origin = 6;
      const pitch = 1.5;
      for (let row = 0; row < 8; row++) {
        const line = mask[row];
        for (let col = 0; col < 8; col++) {
          if (line[col] !== "#") continue;
          let ink = true;
          if (blinking && row <= 2) {
            if (row !== 2) continue;
          }
          const x = origin + col * pitch;
          const y = origin + row * pitch;
          ctx.fillStyle = rgba(C.ink, 0.95);
          ctx.fillRect(Math.floor(x * cell), Math.floor(y * cell), Math.ceil(cell * pitch) - 1, Math.ceil(cell * pitch) - 1);
          if (!blinking && (face === "smile" || face === "wow" || face === "sparkle") && row <= 2 && col > 0) {
            ctx.fillStyle = rgba(C.paper, 0.85);
            ctx.fillRect(Math.floor(x * cell), Math.floor(y * cell), Math.max(1, cell * 0.4), Math.max(1, cell * 0.4));
          }
        }
      }
      ctx.fillStyle = rgba(C.blush, face === "sparkle" ? 0.75 : 0.45);
      ctx.fillRect(Math.floor((cx - 6.2) * cell), Math.floor((cy + 1.4) * cell), Math.ceil(cell), Math.ceil(cell * 0.7));
      ctx.fillRect(Math.floor((cx + 5.2) * cell), Math.floor((cy + 1.4) * cell), Math.ceil(cell), Math.ceil(cell * 0.7));
    }

    function draw(now) {
      const css = fit();
      if (!css) return;
      const px = canvas.width;
      ctx.clearRect(0, 0, px, px);
      awake += (awakeTarget - awake) * 0.1;
      const cell = px / GRID;
      const cx = 12;
      const cy = 12;
      const r = (BODY / 2) * (0.9 + awake * 0.12);
      if (!reduced() && now > nextBlink && phase !== "sleep") {
        blinkUntil = now + 120;
        nextBlink = now + 2600 + Math.random() * 2600;
      }
      for (let y = 0; y < GRID; y++) {
        for (let x = 0; x < GRID; x++) {
          const dx = x - cx;
          const dy = y - cy;
          const d = Math.sqrt(dx * dx + dy * dy * 1.04);
          if (d > r) continue;
          const nx = dx / r;
          const ny = dy / r;
          const lit = 0.52 + (-nx * 0.28 - ny * 0.36);
          let col = C.purple;
          if (d > r - 0.9) col = C.purpleD;
          if (ny < -0.18 && lit > 0.68) col = C.teal;
          if (phase === "blocked" && d > r - 1.1) col = C.warm;
          ctx.fillStyle = rgba(col, Math.min(1, 0.32 + lit * 0.75));
          ctx.fillRect(Math.floor(x * cell), Math.floor(y * cell), Math.ceil(cell) - 1, Math.ceil(cell) - 1);
        }
      }
      drawFace(cell, cx, cy, now);
      bits = bits.filter((s) => now - s.t < s.life);
      const bound = GRID * 0.48;
      bits.forEach((s) => {
        const k = (now - s.t) / s.life;
        let x;
        let y;
        if (s.kind === "whirl") {
          const ang = s.a + (now - s.t) * s.spin * 0.018;
          const rad = 2.2 + k * 4.4;
          const taper = 0.55 + k * 0.7;
          x = cx + Math.cos(ang) * rad * taper;
          y = cy - 1.2 + Math.sin(ang) * rad * 0.55 - k * 1.4;
        } else if (s.kind === "boom") {
          x = cx + Math.cos(s.a) * (s.r + k * 6.2);
          y = cy + Math.sin(s.a) * (s.r + k * 6.2) + k * 1.4;
        } else if (s.kind === "spark") {
          x = cx + Math.cos(s.a) * 1.2;
          y = cy - 6 - k * 4;
        } else {
          x = cx + Math.cos(s.a) * (s.r + k * 4.2);
          y = cy + Math.sin(s.a) * (s.r + k * 4.2);
        }
        const dx = x - cx;
        const dy = y - cy;
        if (Math.sqrt(dx * dx + dy * dy) > bound) return;
        ctx.fillStyle = rgba(s.col, 0.9 * (1 - k));
        ctx.fillRect(Math.floor(x * cell), Math.floor(y * cell), Math.ceil(cell) - 1, Math.ceil(cell) - 1);
      });
      if (major && now > major.until) major = null;
    }

    function loop(now) {
      const dt = Math.min(32, now - (lastT || now));
      lastT = now;
      draw(now + dt * 0);
      raf = requestAnimationFrame(loop);
    }
    function start() {
      if (!raf) raf = requestAnimationFrame(loop);
    }
    function stop() {
      if (raf) cancelAnimationFrame(raf);
      raf = 0;
    }

    const ro = new ResizeObserver(() => fit());
    ro.observe(wrap);
    reducedMq.addEventListener("change", () => {
      if (reduced()) cancelEffects();
    });
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) stop();
      else {
        bits = bits.filter((s) => performance.now() - s.t < s.life);
        start();
      }
    });
    start();
    return { impulse, setPhase, setAwakeTarget, start, stop, cancelEffects, snapshot };
  };
})();
