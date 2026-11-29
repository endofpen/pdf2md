"use strict";
/* Hintergrund: ein wild gewachsenes Netz aus Knoten und Verbindungen, durch das Impulse laufen.

   Das Netz löst von selbst aus: in unregelmäßigen Abständen leuchtet ein zufälliger Knoten auf und
   schickt Impulse durch seine Verbindungen. Dazu Impulse beim Laden der Seite, pro umgewandelter
   Seite und als Welle, wenn eine Umwandlung fertig ist. Zwischendurch steht das Netz still und
   rechnet nicht.
   Bei „Bewegung reduzieren“ bleibt es ganz stehen.

   Einstellbar in der Oberfläche (Knopf „Netz“ in der Kopfzeile), gespeichert unter pdf2md.net.

   Schnittstelle für app.js (window.pdf2mdNet): progress(job.progress), burst(), pulse(),
   settings(), configure(änderungen), DEFAULTS. */
(() => {
  const canvas = document.getElementById("net");
  const ctx = canvas && canvas.getContext && canvas.getContext("2d");
  if (!ctx) return;

  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const motion = () => !reduced.matches && cfg.show;
  const MAX_PULSES = 360;
  const PAUSE_MIN = 1500, PAUSE_MAX = 6000;  // ms zwischen zwei Impulsen, jedes Mal neu gewürfelt
  // show: Netz anzeigen; auto: Impulse von selbst
  const DEFAULTS = Object.freeze({ show: true, auto: true });
  const KEY = "pdf2md.net";
  let cfg = { ...DEFAULTS };
  try {
    const saved = JSON.parse(localStorage.getItem(KEY)) || {};
    for (const k of Object.keys(DEFAULTS)) if (k in saved) cfg[k] = saved[k];
  } catch {}

  let W = 0, H = 0, dpr = 1;
  let nodes = [], edges = [], pulses = [];
  let colors = {};
  let raf = 0, last = 0;

  // ---------------------------------------------------------------- Aufbau
  function rng(seed) {  // reproduzierbarer Zufall (mulberry32): gleiches Netz bei gleicher Fenstergröße
    return () => {
      seed |= 0; seed = seed + 0x6D2B79F5 | 0;
      let t = Math.imul(seed ^ seed >>> 15, 1 | seed);
      t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
      return ((t ^ t >>> 14) >>> 0) / 4294967296;
    };
  }
  const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

  function readColors() {
    const m = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim().match(/^#([0-9a-f]{6})$/i);
    colors = {
      accent: m ? [0, 2, 4].map(i => parseInt(m[1].slice(i, i + 2), 16)).join(",") : "90,185,252",
      dark: document.documentElement.dataset.theme === "dark",
    };
  }
  const accent = a => `rgba(${colors.accent},${Math.max(0, Math.min(1, a)).toFixed(3)})`;

  function build() {
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    W = window.innerWidth; H = window.innerHeight;
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
    nodes = []; edges = []; pulses = [];
    const rand = rng(Math.round(W / 80) * 7919 + Math.round(H / 80));
    // dicht: etwa ein Knoten auf 80 × 80 px (1440 × 900: rund 200), auf dem Handy etwa 50
    const count = Math.max(48, Math.min(320, Math.round(W * H / 6400)));
    // „Best candidate“: zufällig verteilt, aber ohne Klumpen
    for (let i = 0; i < count; i++) {
      let best = null, bestD = -1;
      for (let k = 0; k < 12; k++) {
        const c = { x: 12 + rand() * (W - 24), y: 64 + rand() * (H - 80) };
        const d = nodes.reduce((m, n) => Math.min(m, Math.hypot(n.hx - c.x, n.hy - c.y)), 1e9);
        if (d > bestD) { best = c; bestD = d; }
      }
      // wenige größere Knotenpunkte, viele kleine
      const hub = rand() < .12;
      nodes.push({ hx: best.x, hy: best.y, x: best.x, y: best.y, vx: 0, vy: 0, act: 0, r: hub ? 2.4 + rand() * 1.2 : 1 + rand() * 1.1, hub, adj: [] });
    }
    // jeder Knoten mit seinen 2–3 nächsten Nachbarn verbunden, zu lange Verbindungen weggelassen
    const maxLen = Math.sqrt(W * H / count) * 1.9;
    for (const n of nodes) {
      const near = nodes.filter(m => m !== n).sort((a, b) => dist(a, n) - dist(b, n)).slice(0, 2 + (rand() < .4 ? 1 : 0));
      for (const m of near) {
        if (dist(n, m) > maxLen || n.adj.some(e => e.a === m || e.b === m)) continue;
        const e = { a: n, b: m, act: 0 };
        edges.push(e); n.adj.push(e); m.adj.push(e);
      }
    }
  }

  // ---------------------------------------------------------------- Impulse
  function fire(n, strength, from = null) {
    if (!motion() || strength < .14) return;
    n.act = Math.max(n.act, strength);
    for (const e of n.adj) {
      const other = e.a === n ? e.b : e.a;
      if (other === from || pulses.length > MAX_PULSES) continue;
      pulses.push({ e, from: n, to: other, t: 0, s: strength * (.74 + Math.random() * .18), speed: 1.3 + Math.random() * .6 });
    }
    kick();
  }
  const randomNode = () => nodes[Math.floor(Math.random() * nodes.length)];

  function pulse(strength = .7) { if (nodes.length) fire(randomNode(), strength); }

  function burst() {  // Umwandlung fertig: eine Welle von mehreren Stellen aus
    for (let i = 0; i < 4; i++) setTimeout(() => pulse(1), i * 140);
  }

  function intro() {  // einmal beim Laden
    if (!motion()) return;
    for (let i = 0; i < 3; i++) setTimeout(() => pulse(.85), 300 + i * 200);
  }

  // ein zufälliger Knoten leuchtet auf; der nächste Termin wird jedes Mal neu gewürfelt
  function autoPulse() {
    if (cfg.auto && !document.hidden) pulse(.6 + Math.random() * .35);
    setTimeout(autoPulse, PAUSE_MIN + Math.random() * (PAUSE_MAX - PAUSE_MIN));
  }

  let lastProgress = "";
  function progress(p) {  // ein Impuls pro umgewandelter Seite bzw. Datei
    if (!p) return;
    const key = `${p.finished}/${p.current ? p.current.page : 0}`;
    if (key !== lastProgress) { lastProgress = key; pulse(.6); }
  }

  // ---------------------------------------------------------------- Bewegung
  function step(dt) {
    let busy = pulses.length > 0;
    for (const n of nodes) {
      const fx = (n.hx - n.x) * 40, fy = (n.hy - n.y) * 40;  // Feder zurück an den Platz
      n.vx = (n.vx + fx * dt) * Math.pow(.004, dt);
      n.vy = (n.vy + fy * dt) * Math.pow(.004, dt);
      n.x += n.vx * dt; n.y += n.vy * dt;
      n.act *= Math.pow(.2, dt);
      if (Math.abs(n.vx) + Math.abs(n.vy) > 1 || n.act > .02) busy = true;
    }
    for (const e of edges) { e.act *= Math.pow(.08, dt); if (e.act > .02) busy = true; }
    const arrived = [];
    pulses = pulses.filter(p => {
      p.t += dt * p.speed;
      p.e.act = Math.max(p.e.act, p.s * .9);
      if (p.t >= 1) { arrived.push(p); return false; }
      return true;
    });
    for (const p of arrived) if (p.to.act < p.s * .6) fire(p.to, p.s * .72, p.from);
    return busy;
  }

  // ---------------------------------------------------------------- Zeichnen
  function draw() {
    if (!W || !cfg.show) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    const base = colors.dark ? .2 : .16;
    ctx.lineCap = "round";
    for (const e of edges) {
      ctx.strokeStyle = accent(base + e.act * .5);
      ctx.lineWidth = .8 + e.act * .9;
      ctx.beginPath(); ctx.moveTo(e.a.x, e.a.y); ctx.lineTo(e.b.x, e.b.y); ctx.stroke();
    }
    for (const p of pulses) {  // Signal, das an der Verbindung entlangläuft, mit kurzem Schweif
      const t0 = Math.max(0, p.t - .18);
      const x = p.from.x + (p.to.x - p.from.x) * p.t, y = p.from.y + (p.to.y - p.from.y) * p.t;
      ctx.strokeStyle = accent(.2 + p.s * .45);
      ctx.lineWidth = 1.2 + p.s;
      ctx.beginPath(); ctx.moveTo(p.from.x + (p.to.x - p.from.x) * t0, p.from.y + (p.to.y - p.from.y) * t0); ctx.lineTo(x, y); ctx.stroke();
      ctx.fillStyle = accent(.45 + p.s * .55);
      ctx.beginPath(); ctx.arc(x, y, 1.2 + p.s * 1.2, 0, Math.PI * 2); ctx.fill();
    }
    for (const n of nodes) {
      const r = n.r + n.act * 2;
      if (n.act > .05) {
        ctx.fillStyle = accent(n.act * .16);
        ctx.beginPath(); ctx.arc(n.x, n.y, r * 3.4, 0, Math.PI * 2); ctx.fill();
      }
      ctx.fillStyle = accent((n.hub ? .42 : .3) + n.act * .6);
      ctx.beginPath(); ctx.arc(n.x, n.y, r, 0, Math.PI * 2); ctx.fill();
    }
  }

  function frame(t) {
    // der Zeitstempel des ersten Bilds liegt oft vor dem performance.now() aus kick(): nie negativ,
    // sonst wächst die Aktivierung statt abzuklingen und Radien werden negativ (arc() wirft)
    const dt = Math.min(.05, Math.max(0, (t - last) / 1000));
    last = t;
    const busy = step(dt);
    draw();
    raf = busy && !document.hidden ? requestAnimationFrame(frame) : 0;
  }
  function kick() {
    if (raf || document.hidden || !cfg.show) return;
    last = performance.now();
    raf = requestAnimationFrame(frame);
  }

  // ---------------------------------------------------------------- Ereignisse
  let resizeTimer;
  window.addEventListener("resize", () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(() => { build(); draw(); }, 120); });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) kick(); });
  new MutationObserver(() => { readColors(); draw(); }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  reduced.addEventListener("change", () => { pulses = []; draw(); });

  function configure(changes) {  // aus der Oberfläche: übernehmen, speichern, sofort anwenden
    cfg = { ...cfg, ...changes };
    try { localStorage.setItem(KEY, JSON.stringify(cfg)); } catch {}
    canvas.hidden = !cfg.show;
    if (cfg.show) { draw(); kick(); }
  }

  canvas.hidden = !cfg.show;
  readColors();
  build();
  draw();
  intro();
  setTimeout(autoPulse, 2000);
  window.pdf2mdNet = { progress, burst, pulse, configure, settings: () => ({ ...cfg }), DEFAULTS };
})();
