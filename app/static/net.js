"use strict";
/* Hintergrund: ein wild gewachsenes Netz aus Knoten und Verbindungen, durch das Impulse laufen.

   Impulse gibt es nur, wenn etwas passiert: der Zeiger kommt einem Knoten nahe, beim Laden der
   Seite einmal, pro umgewandelter Seite und als Welle, wenn eine Umwandlung fertig ist. Ein
   Mausklick löst eine Schockwelle aus, die Knoten nach außen stößt und aufleuchten lässt. In Ruhe
   steht das Netz still und rechnet nicht. Bei „Bewegung reduzieren“ bleibt es stehen, nur das
   Aufleuchten in Zeigernähe bleibt.

   Der Zeiger wird am ganzen Fenster verfolgt, also auch über den (durchscheinenden) Flächen.

   Einstellbar in der Oberfläche (Knopf „Netz“ in der Kopfzeile), gespeichert unter pdf2md.net.

   Schnittstelle für app.js (window.pdf2mdNet): progress(job.progress), burst(), pulse(),
   shock(x, y), settings(), configure(änderungen), DEFAULTS. */
(() => {
  const canvas = document.getElementById("net");
  const ctx = canvas && canvas.getContext && canvas.getContext("2d");
  if (!ctx) return;

  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const motion = () => !reduced.matches && cfg.show;
  const GLOW = 190, FIRE = 22, MAX_PULSES = 360;
  // push: Ausweichen vor dem Zeiger (px); kick: Stoß der Schockwelle (px/s); range: px; speed: px/s
  const DEFAULTS = Object.freeze({ show: true, shock: true, kick: 420, range: 650, speed: 750, push: 150 });
  const KEY = "pdf2md.net";
  let cfg = { ...DEFAULTS };
  try { Object.assign(cfg, JSON.parse(localStorage.getItem(KEY)) || {}); } catch {}

  let W = 0, H = 0, dpr = 1;
  let nodes = [], edges = [], pulses = [], waves = [];
  let colors = {};
  const pointer = { x: -1e4, y: -1e4, seen: 0 };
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
    nodes = []; edges = []; pulses = []; waves = [];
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

  function shock(x, y) {  // Mausklick: Ring, der sich vom Klickpunkt ausbreitet
    if (!motion() || !cfg.shock || !nodes.length) return;
    waves.push({ x, y, r: 0 });
    kick();
  }

  let lastProgress = "";
  function progress(p) {  // ein Impuls pro umgewandelter Seite bzw. Datei
    if (!p) return;
    const key = `${p.finished}/${p.current ? p.current.page : 0}`;
    if (key !== lastProgress) { lastProgress = key; pulse(.6); }
  }

  // ---------------------------------------------------------------- Bewegung
  function step(dt) {
    let busy = pulses.length > 0 || waves.length > 0;
    const near = performance.now() - pointer.seen < 1200;
    for (const w of waves) {  // Knoten, die die Wellenfront in diesem Schritt überstreicht, bekommen einen Stoß
      const r0 = w.r;
      w.r += cfg.speed * dt;
      const fall = Math.max(0, 1 - w.r / cfg.range);
      for (const n of nodes) {
        const dx = n.x - w.x, dy = n.y - w.y, d = Math.hypot(dx, dy);
        if (d < r0 || d >= w.r || d < .1) continue;
        n.vx += dx / d * cfg.kick * fall; n.vy += dy / d * cfg.kick * fall;
        n.act = Math.max(n.act, fall * .8);
        for (const e of n.adj) e.act = Math.max(e.act, fall * .6);
      }
    }
    waves = waves.filter(w => w.r < cfg.range);
    for (const n of nodes) {
      let fx = (n.hx - n.x) * 40, fy = (n.hy - n.y) * 40;  // Feder zurück an den Platz
      if (motion() && near) {
        const dx = n.x - pointer.x, dy = n.y - pointer.y, d = Math.hypot(dx, dy);
        if (d < cfg.push && d > .1) { const f = (1 - d / cfg.push) ** 2 * 850; fx += dx / d * f; fy += dy / d * f; }
        if (d < FIRE && n.act < .15) fire(n, .9);
      }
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
    return busy || near;
  }

  // ---------------------------------------------------------------- Zeichnen
  function draw() {
    if (!W || !cfg.show) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    const base = colors.dark ? .2 : .16;
    const glowAt = (x, y) => Math.max(0, 1 - Math.hypot(x - pointer.x, y - pointer.y) / GLOW);
    ctx.lineCap = "round";
    for (const e of edges) {
      // Verbindungen in Zeigernähe leuchten auf (auch bei reduzierter Bewegung, das ist keine Bewegung)
      const glow = glowAt((e.a.x + e.b.x) / 2, (e.a.y + e.b.y) / 2);
      ctx.strokeStyle = accent(base + glow * glow * .4 + e.act * .5);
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
    for (const w of waves) {  // Wellenfront als feiner, ausblendender Ring
      const fall = 1 - w.r / cfg.range;
      ctx.strokeStyle = accent(fall * fall * .35);
      ctx.lineWidth = 1 + fall * 2;
      ctx.beginPath(); ctx.arc(w.x, w.y, w.r, 0, Math.PI * 2); ctx.stroke();
    }
    for (const n of nodes) {
      const glow = glowAt(n.x, n.y);
      const r = n.r + n.act * 2 + glow * .6;
      if (n.act > .05 || (n.hub && glow > .2)) {
        ctx.fillStyle = accent(Math.max(n.act, n.hub ? glow * .6 : 0) * .16);
        ctx.beginPath(); ctx.arc(n.x, n.y, r * 3.4, 0, Math.PI * 2); ctx.fill();
      }
      ctx.fillStyle = accent((n.hub ? .42 : .3) + glow * .4 + n.act * .6);
      ctx.beginPath(); ctx.arc(n.x, n.y, r, 0, Math.PI * 2); ctx.fill();
    }
  }

  function frame(t) {
    const dt = Math.min(.05, (t - last) / 1000 || .016);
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
  window.addEventListener("pointermove", e => {
    pointer.x = e.clientX; pointer.y = e.clientY; pointer.seen = performance.now();
    if (motion()) kick(); else draw();
  }, { passive: true });
  // nicht im Einstell-Panel: dort löst das Loslassen eines Reglers die Probewelle aus
  window.addEventListener("pointerdown", e => { if (e.button === 0 && !e.target.closest?.("#net-settings")) shock(e.clientX, e.clientY); }, { passive: true });
  document.addEventListener("pointerleave", () => { pointer.x = pointer.y = -1e4; draw(); });
  let resizeTimer;
  window.addEventListener("resize", () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(() => { build(); draw(); }, 120); });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) kick(); });
  new MutationObserver(() => { readColors(); draw(); }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  reduced.addEventListener("change", () => { pulses = []; waves = []; draw(); });

  function configure(changes) {  // aus der Oberfläche: übernehmen, speichern, sofort anwenden
    cfg = { ...cfg, ...changes };
    try { localStorage.setItem(KEY, JSON.stringify(cfg)); } catch {}
    canvas.hidden = !cfg.show;
    if (!cfg.shock) waves = [];
    if (cfg.show) { draw(); kick(); }
  }

  canvas.hidden = !cfg.show;
  readColors();
  build();
  draw();
  intro();
  window.pdf2mdNet = { progress, burst, pulse, shock, configure, settings: () => ({ ...cfg }), DEFAULTS };
})();
