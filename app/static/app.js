"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const store = {
  get(k, d) { try { const v = localStorage.getItem("pdf2md." + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("pdf2md." + k, JSON.stringify(v)); } catch {} },
};

let info = { file_types: [] };  // folder_mode fehlt, solange der Server nicht geantwortet hat
let mode = "upload";
let files = [];
let pollTimer = null;
let scanTimer = null;
let lastScan = null;

const btn = $("#convert");
const STATUS = {
  pending: { label: "Wartend", icon: "clock" },
  running: { label: "Läuft", icon: "loader" },
  done: { label: "Fertig", icon: "check" },
  error: { label: "Fehler", icon: "alert" },
  skipped: { label: "Übersprungen", icon: "skip" },
  cancelled: { label: "Abgebrochen", icon: "stop" },
};
// Optionsfelder tragen data-option; ihre id ist der Name des Formularfelds (siehe app/options.py)
const optionFields = () => $$("[data-option]");
const EXT_TYPE = {};

// ------------------------------------------------------------------ Helfer
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const icon = (name, cls = "ic") => `<svg class="${cls}" aria-hidden="true"><use href="#i-${name}"/></svg>`;
const fmtSize = b => b < 1024 * 1024 ? `${Math.max(1, Math.round(b / 1024))} KB` : `${(b / 1048576).toFixed(1)} MB`;
const fmtDate = s => {
  const d = new Date(s);
  if (isNaN(d)) return s;
  const today = new Date();
  const time = d.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
  return d.toDateString() === today.toDateString() ? `Heute, ${time}` : `${d.toLocaleDateString("de-DE")}, ${time}`;
};
const typeOf = name => EXT_TYPE["." + String(name).split(".").pop().toLowerCase()] || "pdf";
const typeBadge = t => `<span class="ftype ${t || ""}">${icon(t || "file")}</span>`;
const typeIcon = name => typeBadge(typeOf(name));
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const pill = status => { const s = STATUS[status] || { label: status, icon: "skip" }; return `<span class="pill ${status}">${icon(s.icon)}${s.label}</span>`; };

function setStatus(text, isError = false) {
  const el = $("#status");
  el.textContent = text;
  el.classList.toggle("err", isError);
}
let toastTimer;
function toast(text) {
  const t = $("#toast");
  t.textContent = text;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), 2200);
}
async function api(url, opts) {
  const res = await fetch(url, opts);
  const isJson = (res.headers.get("content-type") || "").includes("json");
  const data = isJson ? await res.json() : await res.text();
  if (!res.ok) throw new Error((data && data.detail) || res.statusText);
  return data;
}

// ------------------------------------------------------------------ Darstellung
const darkQuery = matchMedia("(prefers-color-scheme: dark)");
function applyTheme(pref) {
  const dark = pref === "dark" || (pref === "system" && darkQuery.matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  $$("[data-theme-pref]").forEach(b => b.setAttribute("aria-checked", String(b.dataset.themePref === pref)));
}
$$("[data-theme-pref]").forEach(b => b.onclick = () => { store.set("theme", b.dataset.themePref); applyTheme(b.dataset.themePref); });
darkQuery.addEventListener("change", () => applyTheme(store.get("theme", "system")));
applyTheme(store.get("theme", "system"));

// ------------------------------------------------------------------ Hintergrund-Netz
(() => {
  const net = window.pdf2mdNet, panel = $("#net-settings"), toggle = $("#net-toggle");
  if (!net || !panel.showPopover) { toggle.hidden = true; return; }  // ohne Netz oder Popover-API: kein Knopf
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  function render() {
    const s = net.settings();
    $("#net-show").checked = s.show;
    $("#net-auto").checked = s.auto;
    $("#net-auto").disabled = !s.show || reduced.matches;
    $("#net-reduced").hidden = !reduced.matches;
  }
  $("#net-show").onchange = e => { net.configure({ show: e.target.checked }); render(); };
  $("#net-auto").onchange = e => { net.configure({ auto: e.target.checked }); render(); };
  panel.addEventListener("toggle", e => toggle.setAttribute("aria-expanded", String(e.newState === "open")));
  reduced.addEventListener("change", render);
  toggle.setAttribute("aria-expanded", "false");
  render();
})();

// ------------------------------------------------------------------ Start
async function init() {
  // Der Server kann gerade (neu) starten: kurz weiter versuchen statt still mit leeren Werten weiterzumachen
  for (let i = 0; ; i++) {
    try { info = await api("api/info"); break; }
    catch { if (i >= 20) { toast("pdf2md antwortet nicht. Läuft start.bat noch? Dann die Seite neu laden."); break; } }
    await new Promise(r => setTimeout(r, 500));
  }
  for (const t of info.file_types) for (const e of t.extensions) EXT_TYPE[e] = t.id;
  const exts = info.file_types.flatMap(t => t.extensions);
  $("#file").accept = exts.join(",");
  $("#accepted").textContent = info.file_types.map(t => t.label).join(", ") + `. Bis ${info.max_upload_mb || 200} MB pro Datei.`;

  const savedTypes = store.get("types", ["pdf", "word", "powerpoint"]);
  $("#types").innerHTML = info.file_types.map(t => `
    <label class="type-card">
      <input type="checkbox" value="${t.id}" ${savedTypes.includes(t.id) ? "checked" : ""}>
      <span class="ftype ${t.id}">${icon(t.id)}</span>
      <span class="t-text"><span class="t-label">${esc(t.label)}</span><span class="t-ext">${esc(t.extensions.join(" "))}</span></span>
      <span class="t-check">${icon("check")}</span>
    </label>`).join("");
  $$("#types input").forEach(i => i.onchange = () => { store.set("types", selectedTypes()); scheduleScan(0); });

  $("#folder-path").value = store.get("folder", "");
  if (info.folder_mode === false) {
    $("#folder-disabled").hidden = false;
    $("#folder-path").disabled = $("#browse").disabled = true;
  }

  await loadModels();
  const saved = store.get("options", {});
  for (const el of optionFields()) {
    if (saved[el.id] === undefined) continue;
    if (el.type === "checkbox") el.checked = saved[el.id]; else el.value = saved[el.id];
  }
  for (const el of optionFields()) el.addEventListener("change", saveOptions);
  $("#chunks").addEventListener("change", syncChunkField);
  syncChunkField();
  if ($("#vision_model").selectedIndex < 0) $("#vision_model").selectedIndex = 0;  // gespeichertes Modell gelöscht
  for (const id of ["describe_images", "ocr", "ocr_engine"]) $("#" + id).addEventListener("change", syncVisionField);
  syncVisionField();

  setMode(store.get("mode", "upload"));
  const jobs = await loadHistory();
  const running = jobs.find(j => j.state === "running" || j.state === "queued");
  if (running) trackJob(running.id);
}

function saveOptions() {
  const o = {};
  for (const el of optionFields()) o[el.id] = el.type === "checkbox" ? el.checked : el.value;
  store.set("options", o);
}
function syncChunkField() { $("#chunk-size-field").hidden = !$("#chunks").checked; }
// Das Vision-Modell wird gebraucht für Bildbeschreibungen und wenn es Seiten lesen soll
function syncVisionField() {
  const ocr = $("#ocr").checked;
  $("#ocr-engine-field").hidden = !ocr;
  $("#vision-field").hidden = !($("#describe_images").checked || (ocr && $("#ocr_engine").value !== "builtin"));
}
function optionsForm(fd) {
  for (const el of optionFields()) fd.append(el.id, el.type === "checkbox" ? String(el.checked) : el.value);
  if ($("#password").value) fd.append("password", $("#password").value);
}

// ------------------------------------------------------------------ Navigation
$$("[data-nav]").forEach(b => b.addEventListener("click", e => { e.preventDefault(); navigate(b.dataset.nav); }));
function navigate(view) {
  $$(".nav-item").forEach(b => {
    b.classList.toggle("active", b.dataset.nav === view);
    if (b.dataset.nav === view) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  });
  $("#view-convert").hidden = view !== "convert";
  $("#view-history").hidden = view !== "history";
  if (view === "history") { $("#history-results").innerHTML = ""; loadHistory(); }
  window.scrollTo({ top: 0 });
}

// ------------------------------------------------------------------ Modus
$$(".seg[data-mode]").forEach(b => b.onclick = () => setMode(b.dataset.mode));
function setMode(m) {
  mode = m;
  store.set("mode", m);
  $$(".seg[data-mode]").forEach(b => b.classList.toggle("active", b.dataset.mode === m));
  $("#panel-upload").hidden = m !== "upload";
  $("#panel-folder").hidden = m !== "folder";
  setStatus("");
  if (m === "folder") scheduleScan(0);
  updateButton();
}
function updateButton() {
  const busy = !$("#progress").hidden;
  if (mode === "upload") {
    btn.disabled = busy || files.length === 0;
    btn.lastChild.textContent = files.length > 1 ? `${files.length} Dateien umwandeln` : "Umwandeln";
  } else {
    const todo = lastScan ? scanTodo(lastScan) : 0;
    btn.disabled = busy || todo === 0;
    btn.lastChild.textContent = todo > 0 ? `${todo} Datei${todo === 1 ? "" : "en"} umwandeln` : "Umwandeln";
  }
}

// ------------------------------------------------------------------ Dateien
const drop = $("#drop");
function renderFiles() {
  $("#filelist-wrap").hidden = files.length === 0;
  const total = files.reduce((a, f) => a + f.size, 0);
  $("#filelist-summary").textContent = `${files.length} Datei${files.length === 1 ? "" : "en"}, zusammen ${fmtSize(total)}`;
  const list = $("#filelist");
  list.innerHTML = "";
  files.forEach((f, i) => {
    const li = document.createElement("li");
    li.innerHTML = `${typeIcon(f.name)}<span class="name" title="${esc(f.name)}">${esc(f.name)}</span><span class="size num">${fmtSize(f.size)}</span>
      <button class="icon-btn" title="Entfernen" aria-label="${esc(f.name)} entfernen">${icon("x")}</button>`;
    $("button", li).onclick = () => { files.splice(i, 1); renderFiles(); };
    list.append(li);
  });
  updateButton();
}
function addFiles(fl) {
  const exts = Object.keys(EXT_TYPE);
  const rejected = [];
  for (const f of fl) {
    const ext = "." + f.name.split(".").pop().toLowerCase();
    if (!exts.includes(ext)) rejected.push(f.name);
    else if (!files.some(x => x.name === f.name && x.size === f.size)) files.push(f);
  }
  renderFiles();
  setStatus(rejected.length ? `Nicht unterstützt: ${rejected.join(", ")}` : "", rejected.length > 0);
}
$("#file").onchange = e => { addFiles(e.target.files); e.target.value = ""; };
$("#clear-files").onclick = () => { files = []; renderFiles(); };
["dragenter", "dragover"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", e => addFiles(e.dataTransfer.files));

// ------------------------------------------------------------------ Ordner
function selectedTypes() { return $$("#types input:checked").map(i => i.value); }
$("#folder-path").addEventListener("input", () => scheduleScan());
$("#recursive").onchange = () => scheduleScan(0);
$("#only_new").onchange = () => { renderScan(); updateButton(); };
function scanTodo(s) { return s.todo[$("#only_new").checked ? "only_new" : "all"]; }

function scheduleScan(delay = 450) {
  clearTimeout(scanTimer);
  scanTimer = setTimeout(runScan, delay);
}
async function runScan() {
  const path = $("#folder-path").value.trim();
  lastScan = null;
  updateButton();
  const out = $("#scan-result");
  if (!path || mode !== "folder") { out.innerHTML = ""; return; }
  const types = selectedTypes();
  if (!types.length) { out.innerHTML = `<div class="error">${icon("alert")}Bitte mindestens einen Dateityp wählen.</div>`; return; }
  out.innerHTML = `<div class="loading">Durchsuche Ordner …</div>`;
  try {
    const q = new URLSearchParams({ path, types: types.join(","), recursive: $("#recursive").checked });
    lastScan = await api("api/scan?" + q);
    store.set("folder", path);
    renderScan();
  } catch (err) {
    out.innerHTML = `<div class="error">${icon("alert")}${esc(err.message)}</div>`;
  }
  updateButton();
}
function renderScan() {
  const s = lastScan;
  if (!s) return;
  const labels = Object.fromEntries(info.file_types.map(t => [t.id, t.label]));
  const types = Object.entries(s.by_type).map(([t, n]) => `${n} ${labels[t] || t}`).join(", ");
  const stats = [[s.total, "gefunden"], [scanTodo(s), "werden umgewandelt"]];
  if (s.current) stats.push([s.current, "bereits aktuell"]);
  if (s.foreign) stats.push([s.foreign, "eigene .md (geschützt)"]);
  $("#scan-result").innerHTML = `<div class="scan-box">
    ${stats.map(([v, k]) => `<div class="scan-stat"><span class="big">${v}</span><span>${k}</span></div>`).join("")}
    ${types ? `<div class="types">${esc(types)}</div>` : ""}</div>`;
}

// Ordner-Browser
const dlg = $("#browser");
let browsePath = null;
$("#browse").onclick = async () => {
  await browse($("#folder-path").value.trim() || null);
  dlg.showModal();
};
$("#up").onclick = () => dlg.dataset.parent && browse(dlg.dataset.parent);
$("#choose").onclick = e => {
  if (!browsePath) { e.preventDefault(); return; }
  $("#folder-path").value = browsePath;
  scheduleScan(0);
};
async function browse(path) {
  let data;
  try { data = await api("api/fs" + (path ? "?path=" + encodeURIComponent(path) : "")); }
  catch { data = await api("api/fs"); }
  browsePath = data.path;
  dlg.dataset.parent = data.parent || "";
  $("#up").disabled = !data.parent;
  $("#choose").disabled = !data.path;
  $("#browser-path").textContent = data.path || "Startpunkt wählen";
  $("#locations").innerHTML = "";
  for (const loc of data.locations) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "loc"; b.title = loc.path;
    const ic = /Laufwerk|^\/$|^\/mnt|^\/media/.test(loc.name) ? "drive" : loc.name === "Persönlicher Ordner" ? "home" : "folder";
    b.innerHTML = `${icon(ic)}${esc(loc.name)}`;
    b.onclick = () => browse(loc.path);
    $("#locations").append(b);
  }
  const ul = $("#dirs");
  const files = data.files || [], total = data.files_total || 0;
  ul.innerHTML = "";
  $("#dir-summary").innerHTML = data.path ? dirSummary(data.dirs.length, files, total) : "";
  if (!data.path) ul.innerHTML = `<li class="empty-dirs">Wähle oben einen Startpunkt.</li>`;
  else if (!data.dirs.length && !total) ul.innerHTML = `<li class="empty-dirs">Ordner ist leer</li>`;
  for (const d of data.dirs) {
    const li = document.createElement("li");
    li.innerHTML = `<button type="button">${icon("folder")}<span class="name">${esc(d.name)}</span>${icon("chevron", "ic chev")}</button>`;
    $("button", li).onclick = () => browse(d.path);
    ul.append(li);
  }
  // Dateien nur zur Orientierung: umwandelbare farbig, nicht gewählte Typen und andere Dateien abgeblendet
  const chosen = new Set(selectedTypes());
  for (const f of files) {
    const li = document.createElement("li");
    li.className = "file" + (f.type && chosen.has(f.type) ? "" : " off");
    const state = FILE_STATE[f.state];
    li.innerHTML = `${typeBadge(f.type)}
      <span class="name" title="${esc(f.name)}">${esc(f.name)}</span>
      ${state ? `<span class="state ${f.state}" title="${state.title}">${state.label}</span>` : ""}
      <span class="size num">${fmtSize(f.size)}</span>`;
    ul.append(li);
  }
  if (total > files.length) ul.insertAdjacentHTML("beforeend", `<li class="more-files">… und ${total - files.length} weitere Dateien</li>`);
  ul.scrollTop = 0;
}
const FILE_STATE = {
  current: { label: "umgewandelt", title: "Markdown ist aktuell und wird übersprungen" },
  outdated: { label: "veraltet", title: "Original ist neuer als das Markdown" },
  foreign: { label: ".md vorhanden", title: "Eine fremde .md-Datei mit gleichem Namen wird nicht überschrieben" },
};
function dirSummary(nDirs, files, total) {
  const chosen = new Set(selectedTypes());
  const conv = files.filter(f => f.type && chosen.has(f.type)).length;
  // Gezählt wird nur dieser Ordner; Unterordner ganz zu durchsuchen wäre beim Blättern (z. B. durch C:\) zu teuer
  let text = `In diesem Ordner: ${total} Datei${total === 1 ? "" : "en"}`;
  if (total) text += `, davon <strong>${conv}${total > files.length ? "+" : ""} umwandelbar</strong>`;
  if (nDirs) text += $("#recursive").checked
    ? `. ${nDirs === 1 ? "1 Unterordner wird" : `${nDirs} Unterordner werden`} mit durchsucht.`
    : `. ${nDirs} Unterordner (nicht einbezogen).`;
  return text;
}

// ------------------------------------------------------------------ Umwandeln
btn.onclick = async () => {
  btn.disabled = true;
  const fd = new FormData();
  optionsForm(fd);
  try {
    let res;
    if (mode === "upload") {
      files.forEach(f => fd.append("files", f));
      setStatus(`Lade ${files.length} Datei(en) hoch …`);
      res = await api("api/upload", { method: "POST", body: fd });
      files = [];
      renderFiles();
    } else {
      fd.append("path", $("#folder-path").value.trim());
      fd.append("types", selectedTypes().join(","));
      fd.append("recursive", $("#recursive").checked);
      fd.append("only_new", $("#only_new").checked);
      res = await api("api/folder", { method: "POST", body: fd });
    }
    setStatus("");
    trackJob(res.job_id);
  } catch (err) {
    setStatus(err.message, true);
    updateButton();
  }
};

// ------------------------------------------------------------------ Fortschritt
function trackJob(id) {
  clearTimeout(pollTimer);
  navigate("convert");
  $("#results").innerHTML = "";
  $("#progress").hidden = false;
  $("#cancel").disabled = false;
  $("#cancel").onclick = async () => {
    $("#cancel").disabled = true;
    await api(`api/jobs/${id}/cancel`, { method: "POST" }).catch(() => {});
  };
  updateButton();
  const poll = async () => {
    let job;
    try { job = await api(`api/jobs/${id}`); }
    catch (err) { setStatus(err.message, true); $("#progress").hidden = true; updateButton(); return; }
    renderProgress(job);
    if (job.state === "queued" || job.state === "running") {
      pollTimer = setTimeout(poll, 700);
    } else {
      $("#progress").hidden = true;
      window.pdf2mdNet?.burst();
      $("#results").append(renderJob(job));
      updateButton();
      if (mode === "folder") scheduleScan(0);
      loadHistory();
    }
  };
  poll();
}

function renderProgress(job) {
  const { pct, finished, todo, current } = job.progress;
  window.pdf2mdNet?.progress(job.progress);
  $("#bar-total").style.width = `${pct}%`;
  $("#progress-pct").textContent = `${pct} %`;
  $("#progress-title").textContent = job.state === "queued" ? "In Warteschlange" : "Umwandlung läuft";
  $("#progress-text").textContent = `${finished} von ${plural(todo, "Datei", "Dateien")}`;
  $("#current").textContent = current ? current.name + (current.pages > 1 ? `, Seite ${current.page} von ${current.pages}` : "") : "";
}

// ------------------------------------------------------------------ Ergebnisse
function itemDetails(it) {
  if (it.status === "done") {
    const p = [];
    if (it.pages) p.push(it.type === "powerpoint" ? plural(it.pages, "Folie", "Folien") : plural(it.pages, "Seite", "Seiten"));
    if (it.images) p.push(plural(it.images, "Bild", "Bilder"));
    if (it.chunks) p.push(plural(it.chunks, "Abschnitt", "Abschnitte"));
    if (it.seconds !== undefined) p.push(`${String(it.seconds).replace(".", ",")} s`);
    if (it.edited) p.push("von Hand bearbeitet");
    let html = p.join(", ") || "–";
    for (const w of it.warnings || []) html += `<span class="warn-text">${esc(w)}</span>`;
    return html;
  }
  if (it.status === "error") return `<span class="err-text">${esc(it.error)}</span>`;
  if (it.status === "skipped") return `<span class="muted">${esc(it.reason || "")}</span>`;
  return `<span class="muted">–</span>`;
}

async function retry(jobId, idx, password) {
  const fd = new FormData();
  if (idx !== null && idx !== undefined) fd.append("idx", idx);
  if (password) fd.append("password", password);
  try {
    await api(`api/jobs/${jobId}/retry`, { method: "POST", body: fd });
    trackJob(jobId);
  } catch (err) { toast(err.message); }
}

function renderJob(job) {
  const panel = document.createElement("section");
  panel.className = "panel results-panel";
  const counts = { done: 0, error: 0, skipped: 0, cancelled: 0, ...job.counts };
  const isFolder = job.kind === "folder";
  const pages = job.items.reduce((a, i) => a + (i.pages || 0), 0);

  panel.innerHTML = `
    <div class="results-head">
      <div>
        <h2>${icon(isFolder ? "folder" : "check")}${isFolder ? "Ordner umgewandelt" : "Umwandlung abgeschlossen"}</h2>
        ${isFolder ? `<div class="path">${esc(job.title)}</div>` : `<p class="subtle">${fmtDate(job.created)}</p>`}
      </div>
      <div class="results-actions"></div>
    </div>
    <div class="stats">
      <div class="stat ok"><div class="v">${counts.done}</div><div class="k">umgewandelt</div></div>
      <div class="stat ${counts.error ? "err" : ""}"><div class="v">${counts.error}</div><div class="k">Fehler</div></div>
      <div class="stat"><div class="v">${counts.skipped + counts.cancelled}</div><div class="k">übersprungen</div></div>
      <div class="stat"><div class="v">${pages}</div><div class="k">Seiten</div></div>
    </div>
    <div class="filters"></div>
    <div class="table-wrap"><table class="data">
      <thead><tr><th>Datei</th><th>Status</th><th>Details</th><th class="right">Aktionen</th></tr></thead>
      <tbody></tbody>
    </table></div>`;

  const acts = $(".results-actions", panel);
  if (!isFolder && counts.done > 0) {
    acts.insertAdjacentHTML("beforeend", `<a class="btn" href="api/jobs/${job.id}/download">${icon("download")}Alle als ZIP</a>`);
  }
  if (job.retryable) {
    const r = document.createElement("button");
    r.className = "btn";
    r.innerHTML = `${icon("refresh")}Fehlgeschlagene wiederholen`;
    r.onclick = () => retry(job.id, null, null);
    acts.append(r);
  }
  if (job.has_problems) {
    acts.insertAdjacentHTML("beforeend", `<a class="btn" href="api/jobs/${job.id}/report" download
      title="Bericht mit Fehlermeldungen und Umgebung zum Weitergeben, ohne Dokumentinhalte">${icon("bug")}Fehlerbericht</a>`);
  }

  // Filter
  const filterDefs = [["all", "Alle", job.items.length], ["done", "Fertig", counts.done], ["error", "Fehler", counts.error], ["skipped", "Übersprungen", counts.skipped + counts.cancelled]];
  const filters = $(".filters", panel);
  for (const [key, label, n] of filterDefs) {
    if (key !== "all" && !n) continue;
    const b = document.createElement("button");
    b.className = "filter" + (key === "all" ? " active" : "");
    b.innerHTML = `${label}<span class="count">${n}</span>`;
    b.onclick = () => {
      $$(".filter", panel).forEach(x => x.classList.toggle("active", x === b));
      $$("tbody tr", panel).forEach(tr => {
        const st = tr.dataset.status;
        tr.hidden = key !== "all" && !(st === key || (key === "skipped" && st === "cancelled"));
      });
    };
    filters.append(b);
  }
  if (filters.children.length <= 2) filters.hidden = true;

  const tbody = $("tbody", panel);
  for (const it of job.items) {
    const tr = document.createElement("tr");
    tr.dataset.status = it.status;
    const base = `api/jobs/${job.id}/items/${it.idx}`;
    const actions = it.status === "done" ? `
      <button class="icon-btn view" title="Ansehen" aria-label="Ansehen">${icon("eye")}</button>
      <button class="icon-btn edit" title="Bearbeiten" aria-label="Markdown bearbeiten">${icon("pencil")}</button>
      <a class="icon-btn" href="${base}/markdown?download=true" title="${esc(it.md_name)} herunterladen" aria-label="Markdown herunterladen">${icon("download")}</a>` : "";
    tr.innerHTML = `
      <td><div class="file-cell">${typeBadge(it.type)}<div class="fn"><strong title="${esc(it.filename)}">${esc(it.name)}</strong><span>${it.status === "done" || isFolder ? "→\u00a0" + esc(it.target) : ""}</span></div></div></td>
      <td>${pill(it.status)}</td>
      <td class="details">${itemDetails(it)}</td>
      <td><div class="row-actions">${actions}</div></td>`;
    if (it.status === "error" && it.needs_password) {
      const f = document.createElement("form");
      f.className = "pw-inline";
      f.innerHTML = `<input type="password" placeholder="PDF-Passwort" required autocomplete="off"><button class="btn sm primary">Entsperren</button>`;
      f.onsubmit = e => { e.preventDefault(); retry(job.id, it.idx, $("input", f).value); };
      $(".details", tr).append(f);
    }
    const view = $(".view", tr);
    if (view) view.onclick = () => openViewer(job, it, tr);
    const edit = $(".edit", tr);
    if (edit) edit.onclick = () => openViewer(job, it, tr, "edit");
    tbody.append(tr);
  }
  return panel;
}

// ------------------------------------------------------------------ Vorschau
// Links optional das Original-PDF (Seitenbilder vom Server), rechts Vorschau, Rohtext oder Editor.
// Beide Seiten laufen beim Scrollen mit: Bezugspunkte sind die Seitenmarkierungen <!-- Seite N -->.
const viewer = $("#viewer");
const V = { job: null, it: null, base: "", md: "", view: "preview", original: false, leader: null, row: null };
const mdPane = $("#md-pane"), origPane = $("#orig-pane"), editor = $("#viewer-edit");
const wide = matchMedia("(min-width: 900px)");

function closeViewer() {
  if (editor.value !== V.md && !confirm("Ungespeicherte Änderungen verwerfen?")) return;
  viewer.close();
}
$("#viewer-close").onclick = closeViewer;
viewer.addEventListener("click", e => { if (e.target === viewer) closeViewer(); });
viewer.addEventListener("cancel", e => { e.preventDefault(); closeViewer(); });
$$("#viewer .seg").forEach(b => b.onclick = () => setView(b.dataset.view));

function setView(view, keepPage = true) {
  const page = currentPage();
  V.view = view;
  $$("#viewer .seg").forEach(x => x.classList.toggle("active", x.dataset.view === view));
  $("#viewer-preview").hidden = view !== "preview";
  $("#viewer-raw").hidden = view !== "raw";
  editor.hidden = view !== "edit";
  $("#edit-foot").hidden = view !== "edit";
  mdPane.classList.toggle("editing", view === "edit");
  const text = currentText();
  if (view === "preview") $("#viewer-preview").innerHTML = renderMarkdown(previewText(text));
  if (view === "raw") $("#viewer-raw").textContent = text;
  if (view === "edit") editor.focus({ preventScroll: true });
  if (keepPage) requestAnimationFrame(() => scrollMdTo(page, false));
}
const currentText = () => editor.dataset.touched === "1" ? editor.value : V.md;

// Bildverweise ![…](bericht_images/…) auf den Bild-Endpunkt umbiegen (wie Outputs.preview auf dem Server)
function previewText(md) {
  const stem = V.it.md_name.replace(/\.[^.]+$/, "");
  const ref = (stem + "_images").replace(/ /g, "%20").replace(/\(/g, "%28").replace(/\)/g, "%29");
  const re = new RegExp(`(!\\[[^\\]]*\\]\\()${ref.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}/`, "g");
  return md.replace(re, `$1${V.base}/images/`);
}

function renderMarkdown(md) {
  let fm = "";
  const m = md.match(/^---\n([\s\S]*?)\n---\n/);
  if (m) {
    const rows = m[1].split("\n").map(l => {
      const i = l.indexOf(":");
      if (i < 0) return "";
      let v = l.slice(i + 1).trim();
      try { v = JSON.parse(v); } catch {}
      return `<dt>${esc(l.slice(0, i))}</dt><dd>${esc(String(v))}</dd>`;
    }).join("");
    fm = `<div class="fm"><div class="fm-head">Metadaten</div><dl>${rows}</dl></div>`;
    md = md.slice(m[0].length);
  }
  md = md.replace(/^<!-- (Seite|Folie) (\d+) -->$/gm, (_, k, n) => `<div class="page-marker" data-page="${n}">${k} ${n}</div>`);
  return fm + DOMPurify.sanitize(marked.parse(md), { ADD_ATTR: ["data-page"] });
}

// ---- Original-PDF
function setOriginal(on) {
  V.original = on && V.it?.original;
  $("#viewer-original").setAttribute("aria-pressed", String(!!V.original));
  origPane.hidden = !V.original;
  $("#viewer-body").classList.toggle("split", !!V.original);
  viewer.classList.toggle("wide", !!V.original);
  if (V.original && !$("#orig-pages").dataset.loaded) loadPages();
}
$("#viewer-original").onclick = () => {
  const page = currentPage();
  setOriginal(!V.original);
  store.set("viewerOriginal", V.original);
  requestAnimationFrame(() => scrollOrigTo(page));
};

async function loadPages() {
  const box = $("#orig-pages");
  box.dataset.loaded = "1";
  box.innerHTML = `<p class="subtle orig-note">Lade Seiten …</p>`;
  let info;
  try { info = await api(`${V.base}/pages`); }
  catch (err) { box.innerHTML = `<p class="err-text orig-note">${esc(err.message)}</p>`; return; }
  if (info.locked) {
    box.innerHTML = `<p class="subtle orig-note">${icon("lock")}Das PDF ist passwortgeschützt. Seine Seiten lassen sich hier nicht zeigen.</p>`;
    return;
  }
  const px = Math.min(1600, Math.ceil(origPane.clientWidth * (window.devicePixelRatio || 1) / 200) * 200 || 1000);
  box.innerHTML = info.pages.map((p, i) => `
    <figure class="orig-page" data-page="${i + 1}" style="aspect-ratio: ${p.w} / ${p.h}">
      <img loading="lazy" decoding="async" alt="Seite ${i + 1} des Originals" src="${V.base}/pages/${i + 1}.png?w=${px}">
      <span class="orig-no">${i + 1}</span>
    </figure>`).join("");
  $$(".orig-page", box).forEach(f => f.onclick = () => { V.leader = origPane; scrollMdTo(+f.dataset.page, true); });
}

// ---- Mitlaufen beim Scrollen: wer gerade bedient wird, führt
for (const pane of [mdPane, origPane, editor]) {
  for (const ev of ["wheel", "pointerdown", "touchstart", "keydown"]) pane.addEventListener(ev, () => (V.leader = pane), { passive: true });
}
const markersIn = el => $$(".page-marker", el);
function currentPage() {
  if (V.view === "edit") return pageAtOffset(editor.value, editorOffset());
  if (V.view !== "preview") return 1;
  const top = mdPane.getBoundingClientRect().top + 80;
  let page = 1;
  for (const m of markersIn($("#viewer-preview"))) { if (m.getBoundingClientRect().top <= top) page = +m.dataset.page; else break; }
  return page;
}
function pageAtOffset(text, offset) {
  let page = 1;
  for (const m of text.matchAll(/^<!-- (?:Seite|Folie) (\d+) -->$/gm)) { if (m.index <= offset) page = +m[1]; else break; }
  return page;
}
// Textstelle oben im Editor, geschätzt aus der Scrollposition (Zeilen umbrechen, darum anteilig)
function editorOffset() {
  const max = editor.scrollHeight - editor.clientHeight;
  return max > 0 ? Math.round(editor.value.length * editor.scrollTop / max) : 0;
}
function scrollOrigTo(page) {
  if (!V.original) return;
  const f = $(`.orig-page[data-page="${page}"]`, origPane);
  if (f) origPane.scrollTop = f.offsetTop - 12;
}
function scrollMdTo(page, fromUser) {
  if (V.view === "preview") {
    const m = $(`.page-marker[data-page="${page}"]`, $("#viewer-preview"));
    mdPane.scrollTop = m ? m.offsetTop - 16 : (page <= 1 ? 0 : mdPane.scrollTop);
  } else if (V.view === "edit") {
    const i = editor.value.search(new RegExp(`^<!-- (?:Seite|Folie) ${page} -->$`, "m"));
    if (i >= 0) {
      editor.scrollTop = (editor.scrollHeight - editor.clientHeight) * i / Math.max(1, editor.value.length);
      if (fromUser) editor.setSelectionRange(i, i);
    } else if (page <= 1) editor.scrollTop = 0;
  }
}
// Stetiges Mitlaufen: Seitenanfänge sind auf beiden Seiten Stützpunkte, dazwischen wird anteilig
// gerechnet. Im Editor und im Rohtext wird die Höhe aus der Textstelle geschätzt (Zeilen brechen um).
const MARK_RE = /^<!-- (?:Seite|Folie) (\d+) -->$/gm;
function anchors(pane) {
  if (pane === origPane) return { pts: $$(".orig-page", origPane).map(f => [+f.dataset.page, f.offsetTop]), end: origPane.scrollHeight };
  if (pane === mdPane && V.view === "preview")
    return { pts: markersIn($("#viewer-preview")).map(m => [+m.dataset.page, m.offsetTop]), end: mdPane.scrollHeight };
  const text = pane === editor ? editor.value : currentText(), len = Math.max(1, text.length), h = pane.scrollHeight;
  return { pts: [...text.matchAll(MARK_RE)].map(m => [+m[1], h * m.index / len]), end: h };
}
function syncPanes(from, to) {
  const a = anchors(from), b = anchors(to);
  if (!a.pts.length || !b.pts.length) return;
  const maxFrom = from.scrollHeight - from.clientHeight, maxTo = to.scrollHeight - to.clientHeight;
  if (from.scrollTop >= maxFrom - 1) { to.scrollTop = maxTo; return; }
  if (from.scrollTop <= 0) { to.scrollTop = 0; return; }
  const y = from.scrollTop + from.clientHeight * .3;
  const other = new Map(b.pts);
  const pairs = [[0, 0], ...a.pts.filter(([pg]) => other.has(pg)).map(([pg, pos]) => [pos, other.get(pg)]), [a.end, b.end]];
  let i = 0;
  while (i < pairs.length - 2 && pairs[i + 1][0] <= y) i++;
  const [a0, b0] = pairs[i], [a1, b1] = pairs[i + 1];
  const f = a1 > a0 ? Math.min(1, Math.max(0, (y - a0) / (a1 - a0))) : 0;
  to.scrollTop = b0 + f * (b1 - b0) - to.clientHeight * .3;
}
let syncFrame = 0;
function follow(source) {
  if (V.leader !== source || syncFrame || !V.original) return;
  syncFrame = requestAnimationFrame(() => {
    syncFrame = 0;
    syncPanes(source, source === origPane ? (V.view === "edit" ? editor : mdPane) : origPane);
  });
}
mdPane.addEventListener("scroll", () => follow(mdPane), { passive: true });
origPane.addEventListener("scroll", () => follow(origPane), { passive: true });
editor.addEventListener("scroll", () => follow(editor), { passive: true });
editor.addEventListener("click", () => { V.leader = editor; scrollOrigTo(pageAtOffset(editor.value, editor.selectionStart)); });

// ---- Bearbeiten
function syncEditState() {
  const changed = editor.value !== V.md;
  editor.dataset.touched = changed ? "1" : "";
  $("#edit-status").textContent = changed ? "Ungespeicherte Änderungen" : "Keine Änderungen";
  $("#edit-status").classList.toggle("changed", changed);
  $("#edit-save").disabled = $("#edit-discard").disabled = !changed;
}
editor.addEventListener("input", syncEditState);
editor.addEventListener("keydown", e => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") { e.preventDefault(); saveEdit(); }
});
$("#edit-discard").onclick = () => { editor.value = V.md; syncEditState(); };
$("#edit-save").onclick = saveEdit;

async function saveEdit() {
  if (editor.value === V.md) return true;
  const btn = $("#edit-save");
  btn.disabled = true;
  try {
    await api(`${V.base}/markdown`, { method: "PUT", headers: { "Content-Type": "text/markdown; charset=utf-8" }, body: editor.value });
  } catch (err) {
    toast(`Nicht gespeichert: ${err.message}`);
    btn.disabled = false;
    return false;
  }
  V.md = editor.value;
  syncEditState();
  V.it.edited = true;
  if (V.row) $(".details", V.row).innerHTML = itemDetails(V.it);
  toast("Gespeichert");
  return true;
}
// Herunterladen nimmt den gespeicherten Stand: vorher speichern
$("#viewer-dl").addEventListener("click", async e => {
  if (editor.value === V.md) return;
  e.preventDefault();
  if (await saveEdit()) location.href = $("#viewer-dl").href;
});
$("#viewer-copy").onclick = async () => {
  try { await navigator.clipboard.writeText(currentText()); toast("Markdown kopiert"); }
  catch { toast("Kopieren nicht möglich"); }
};

async function openViewer(job, it, row = null, view = "preview") {
  Object.assign(V, { job, it, row, base: `api/jobs/${job.id}/items/${it.idx}`, md: "", leader: null });
  $("#viewer-title").textContent = it.md_name;
  $("#viewer-meta").textContent = it.filename;
  $("#viewer-dl").href = `${V.base}/markdown?download=true`;
  $("#viewer-preview").innerHTML = `<p class="subtle">Lade …</p>`;
  $("#viewer-raw").textContent = "";
  editor.value = "";
  syncEditState();
  $("#orig-pages").innerHTML = "";
  delete $("#orig-pages").dataset.loaded;
  $("#viewer-original").hidden = !it.original;
  V.view = "preview";
  setOriginal(it.original && wide.matches && store.get("viewerOriginal", true));
  viewer.showModal();
  try {
    V.md = await api(`${V.base}/markdown`, { cache: "no-store" });
  } catch {
    $("#viewer-preview").innerHTML = `<p class="err-text">Das Markdown ist nicht mehr da. Es wurde verschoben, umbenannt oder gelöscht. Neu umwandeln legt es wieder an.</p>`;
    return;
  }
  editor.value = V.md;
  syncEditState();
  setView(view, false);
  mdPane.scrollTop = 0;
  origPane.scrollTop = 0;
}

// ------------------------------------------------------------------ Vision-Modelle
// Die Auswahl unter Optionen bestimmt, welches Modell eine Umwandlung nutzt (Option vision_model).
const modelsDlg = $("#models-dlg");
const API_LABEL = { openai: "OpenAI-kompatibel", ollama: "Ollama-API" };
let models = { editable: false, default: null, models: [] };
let currentModel = null;  // Modell im Formular, null = neues Modell
let modelDirty = false;
let clearKey = false;
let probeTimer = null;

async function loadModels() {
  try { models = await api("api/vision/models"); } catch { models = { editable: false, default: null, models: [] }; }
  const sel = $("#vision_model");
  const keep = sel.value;
  sel.innerHTML = models.models.map(m => `<option value="${esc(m.id)}">${esc(m.name)}</option>`).join("");
  if (keep && models.models.some(m => m.id === keep)) sel.value = keep;
}

$("#manage-models").onclick = () => openModels($("#vision_model").value);
$("#models-close").onclick = () => { if (confirmDiscard()) modelsDlg.close(); };
modelsDlg.addEventListener("cancel", e => { if (!confirmDiscard()) e.preventDefault(); });
modelsDlg.addEventListener("close", () => clearInterval(probeTimer));
$("#model-new").onclick = () => { if (confirmDiscard()) showModel(null); };
$$("#model-form input, #model-form select").forEach(el => el.addEventListener("input", () => { modelDirty = true; markProbeStale(); setModelNote(); }));
$("#model-form").onsubmit = e => { e.preventDefault(); $("#model-save").click(); };

function confirmDiscard() { return !modelDirty || confirm("Ungespeicherte Änderungen verwerfen?"); }

async function openModels(id) {
  await loadModels();
  showModel(models.models.find(m => m.id === id) || models.models[0] || null);
  modelsDlg.showModal();
}

function renderModelList() {
  const ul = $("#model-list");
  ul.innerHTML = "";
  for (const m of models.models) {
    const li = document.createElement("li");
    li.innerHTML = `<button type="button" aria-current="${Boolean(currentModel && currentModel.id === m.id)}">
      <span class="m-name"><span>${esc(m.name)}</span>${m.key_set ? icon("key") : ""}</span>
      <span class="m-host" title="${esc(m.url)}">${esc(m.host)}</span>
      ${m.source === "env" ? `<span class="m-source">aus pdf2md.env</span>` : m.source === "builtin" ? `<span class="m-source">Voreinstellung</span>` : ""}</button>`;
    $("button", li).onclick = () => { if (currentModel?.id !== m.id && confirmDiscard()) showModel(m); };
    ul.append(li);
  }
  if (!currentModel && models.editable) {
    ul.insertAdjacentHTML("beforeend", `<li><button type="button" aria-current="true">
      <span class="m-name"><span>Neues Modell</span></span><span class="m-source">noch nicht gespeichert</span></button></li>`);
  }
  $("#model-new").hidden = !models.editable;
  $("#model-io").hidden = !models.editable;
}

// ---- Konfiguration exportieren / importieren
$("#models-export").onclick = async () => {
  const withKeys = $("#export-keys").checked;
  if (withKeys && !confirm("Die Datei enthält dann alle API-Schlüssel im Klartext. Nur an sicheren Orten speichern und nicht weitergeben. Fortfahren?")) return;
  const fd = new FormData();
  fd.append("keys", String(withKeys));
  try {
    const res = await fetch("api/vision/export", { method: "POST", body: fd });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
    const name = (res.headers.get("content-disposition") || "").match(/filename="([^"]+)"/)?.[1] || "pdf2md-modelle.json";
    const url = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href: url, download: name });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast(withKeys ? "Exportiert (mit API-Schlüsseln)" : "Exportiert (ohne API-Schlüssel)");
  } catch (err) { setModelNote(err.message, true); }
};

$("#models-import").onclick = () => { if (confirmDiscard()) $("#models-import-file").click(); };
$("#models-import-file").onchange = async e => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  const fd = new FormData();
  fd.append("file", file);
  try {
    const r = await api("api/vision/import", { method: "POST", body: fd });
    const lines = [];
    if (r.added.length) lines.push(`Neu: ${r.added.join(", ")}`);
    if (r.updated.length) lines.push(`Aktualisiert: ${r.updated.join(", ")}`);
    if (r.unchanged.length) lines.push(`Unverändert: ${r.unchanged.join(", ")}`);
    if (r.skipped.length) lines.push(`Übersprungen: ${r.skipped.map(s => `${s.name} (${s.reason})`).join("; ")}`);
    if (r.missing_keys.length) lines.push(`API-Schlüssel fehlt noch bei: ${r.missing_keys.join(", ")}. Bitte beim Modell eintragen.`);
    await loadModels();
    const first = [...r.missing_keys, ...r.added, ...r.updated][0];
    modelDirty = false;
    showModel(models.models.find(m => m.name === first) || currentModel && models.models.find(m => m.id === currentModel.id) || models.models[0] || null);
    setModelNote(lines.join("\n") || "Die Datei enthielt keine Änderungen.", r.skipped.length > 0 && !r.added.length && !r.updated.length);
    toast("Import abgeschlossen");
  } catch (err) { setModelNote(err.message, true); }
};

function showModel(m, keepProbe = false) {
  currentModel = m;
  modelDirty = false;
  clearKey = false;
  const readOnly = !models.editable || Boolean(m && !m.editable);
  $("#m-name").value = m ? m.name : "";
  $("#m-url").value = m ? m.url : "";
  $("#m-model").value = m ? m.model : "";
  $("#m-key").value = "";
  $("#m-api").value = m ? m.api : "auto";
  $("#m-direct").checked = Boolean(m && m.direct);
  for (const id of ["m-name", "m-url", "m-model", "m-key", "m-api", "m-direct"]) $("#" + id).disabled = readOnly;
  renderProxyHint();
  setModelNote();
  renderKeyHint();
  $("#model-delete").hidden = !m || readOnly;
  $("#model-save").hidden = readOnly;
  $("#model-test").disabled = !models.editable;
  if (!keepProbe) resetProbe();
  renderModelList();
  if (!m && models.editable) setTimeout(() => $("#m-name").focus());
}

function setModelNote(text, isError = false) {
  const note = $("#model-note");
  if (!text) {
    const m = currentModel;
    if (!models.editable) text = "Modelle lassen sich nur an dem Rechner ändern und testen, auf dem pdf2md läuft.";
    else if (m && m.source === "env") text = "Dieses Modell kommt aus der Datei pdf2md.env oder aus Umgebungsvariablen und lässt sich nur dort ändern. Testen geht hier.";
    else if (m && m.source === "builtin") text = "Voreinstellung: ein Ollama auf diesem Rechner. Ein Modell auf einem Server legst du mit „Neues Modell“ an.";
  }
  note.hidden = !text;
  note.textContent = text || "";
  note.classList.toggle("err", isError);
}

function renderProxyHint() {
  const m = currentModel;
  const base = "Für Server im Firmen- oder Heimnetz, die der Web-Proxy nicht erreicht.";
  $("#m-direct-hint").textContent = m && m.proxy && !$("#m-direct").checked
    ? `${base} Zurzeit geht die Verbindung über den Proxy ${m.proxy}.` : base;
}
$("#m-direct").addEventListener("change", renderProxyHint);

function renderKeyHint() {
  const hint = $("#m-key-hint");
  const m = currentModel;
  if (m && m.key_set && !clearKey) {
    $("#m-key").placeholder = "Gespeichert, leer lassen zum Behalten";
    if (m.editable && models.editable) {
      hint.innerHTML = `Ein Schlüssel ist gespeichert. <button type="button" class="link" id="m-key-clear">Schlüssel entfernen</button>`;
      $("#m-key-clear").onclick = () => { clearKey = true; modelDirty = true; renderKeyHint(); markProbeStale(); };
    } else hint.textContent = "Ein Schlüssel ist gesetzt.";
  } else {
    $("#m-key").placeholder = "Nur wenn der Server einen verlangt";
    hint.textContent = clearKey ? "Der Schlüssel wird beim Speichern entfernt." : "Bleibt auf diesem Rechner und wird nie wieder angezeigt.";
  }
}

function modelForm() {
  const fd = new FormData();
  fd.append("name", $("#m-name").value.trim());
  fd.append("url", $("#m-url").value.trim());
  fd.append("model", $("#m-model").value.trim());
  fd.append("api", $("#m-api").value);
  fd.append("direct", String($("#m-direct").checked));
  if ($("#m-key").value) fd.append("key", $("#m-key").value);
  if (clearKey) fd.append("clear_key", "true");
  if (currentModel) fd.append("id", currentModel.id);
  return fd;
}

$("#model-save").onclick = async () => {
  const isNew = !currentModel;
  try {
    const saved = await api(isNew ? "api/vision/models" : `api/vision/models/${currentModel.id}`,
                            { method: isNew ? "POST" : "PUT", body: modelForm() });
    modelDirty = false;
    await loadModels();
    // Ein gerade angelegtes oder geändertes Modell wird auch für die nächste Umwandlung gewählt
    $("#vision_model").value = saved.id;
    saveOptions();
    showModel(models.models.find(m => m.id === saved.id), !$("#probe").classList.contains("stale"));
    toast(`${saved.name} gespeichert`);
  } catch (err) { setModelNote(err.message, true); }
};

$("#model-delete").onclick = async () => {
  const m = currentModel;
  if (!m || !confirm(`Modell „${m.name}“ löschen?`)) return;
  try {
    await api(`api/vision/models/${m.id}`, { method: "DELETE" });
    modelDirty = false;
    await loadModels();
    saveOptions();
    showModel(models.models[0] || null);
    toast(`${m.name} gelöscht`);
  } catch (err) { setModelNote(err.message, true); }
};

$("#model-test").onclick = async () => {
  const btn = $("#model-test");
  let host = $("#m-url").value.trim();
  try { host = new URL(host).host; } catch {}
  const started = Date.now();
  const tick = () => renderProbe({ level: "running", title: "Warte auf Antwort",
    detail: `Das Testbild ist unterwegs zu ${host || "dem Server"}.`, seconds: Math.round((Date.now() - started) / 1000) });
  tick();
  clearInterval(probeTimer);
  probeTimer = setInterval(tick, 1000);
  btn.disabled = true;
  setModelNote();
  try {
    renderProbe(await api("api/vision/test", { method: "POST", body: modelForm() }));
  } catch (err) {
    renderProbe({ level: "error", title: "Test nicht möglich", detail: err.message });
  } finally {
    clearInterval(probeTimer);
    btn.disabled = !models.editable;
  }
};

function renderProbe(r) {
  const probe = $("#probe");
  probe.dataset.level = r.level;
  probe.classList.remove("stale");
  const ic = { running: "loader", ok: "check", warn: "alert", error: "alert" }[r.level];
  const meta = [];
  if (r.seconds !== undefined && r.seconds !== null) meta.push(`${String(r.seconds).replace(".", ",")} s`);
  if (r.api && r.level !== "running") meta.push(API_LABEL[r.api] || r.api);
  $("#probe-text").innerHTML = `
    <p class="probe-title">${ic ? icon(ic) : ""}${esc(r.title)}</p>
    ${r.answer ? `<p class="probe-answer${r.answer.length > 28 ? " long" : ""}">„${esc(r.answer)}“</p>` : ""}
    <p>${esc(r.detail)}</p>
    ${meta.length ? `<p class="probe-meta">${meta.join(", ")}</p>` : ""}`;
}

function resetProbe() {
  const probe = $("#probe");
  probe.dataset.level = "idle";
  probe.classList.remove("stale");
  $("#probe-text").innerHTML = `<p class="probe-title">Verbindung testen</p>
    <p>Schickt dieses Bild an das Modell und fragt nach der Farbe des Kreises. Die Antwort zeigt,
    ob Adresse, Schlüssel und Modellname stimmen und ob das Modell Bilder lesen kann.</p>`;
}

function markProbeStale() {
  const probe = $("#probe");
  if (["ok", "warn", "error"].includes(probe.dataset.level)) probe.classList.add("stale");
}

// ------------------------------------------------------------------ Verlauf
$("#history-refresh").onclick = loadHistory;
async function loadHistory() {
  let jobs = [];
  try { jobs = await api("api/jobs"); } catch {}
  const cnt = $("#history-count");
  cnt.hidden = !jobs.length;
  cnt.textContent = jobs.length;
  const tbody = $("#history");
  tbody.innerHTML = "";
  $("#history-empty").hidden = jobs.length > 0;
  $(".history-table").hidden = !jobs.length;
  for (const j of jobs) {
    const c = j.counts;
    const parts = [];
    if (c.done) parts.push(`<span class="pill done">${icon("check")}${c.done} fertig</span>`);
    if (c.error) parts.push(`<span class="pill error">${icon("alert")}${c.error} Fehler</span>`);
    if (c.skipped) parts.push(`<span class="pill skipped">${c.skipped} übersprungen</span>`);
    if (c.cancelled) parts.push(`<span class="pill cancelled">${c.cancelled} abgebrochen</span>`);
    if (c.pending || c.running) parts.push(`<span class="pill running">${icon("loader")}läuft</span>`);
    const tr = document.createElement("tr");
    const isFolder = j.kind === "folder";
    tr.innerHTML = `
      <td><div class="file-cell"><span class="ftype">${icon(isFolder ? "folder" : "upload")}</span>
        <div class="fn"><span class="kind">${isFolder ? "Ordner" : "Upload"}</span><strong class="h-title">${esc(j.title)}</strong></div></div></td>
      <td class="num" style="white-space:nowrap">${fmtDate(j.created)}</td>
      <td><div style="display:flex;gap:6px;flex-wrap:wrap">${parts.join("")}</div></td>
      <td><div class="row-actions"><button class="icon-btn del" title="Entfernen${isFolder ? "" : " (inkl. Ergebnisse)"}" aria-label="Eintrag entfernen">${icon("trash")}</button></div></td>`;
    tr.onclick = async e => {
      if (e.target.closest(".del")) return;
      const job = await api(`api/jobs/${j.id}`).catch(() => null);
      if (!job) return;
      if (job.state === "running" || job.state === "queued") { trackJob(j.id); return; }
      const box = $("#history-results");
      box.innerHTML = "";
      box.append(renderJob(job));
      box.scrollIntoView({ behavior: "smooth", block: "start" });
    };
    $(".del", tr).onclick = async () => {
      await api(`api/jobs/${j.id}`, { method: "DELETE" }).catch(() => {});
      $("#history-results").innerHTML = "";
      loadHistory();
    };
    tbody.append(tr);
  }
  return jobs;
}

init();
