"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const store = {
  get(k, d) { try { const v = localStorage.getItem("pdf2md." + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("pdf2md." + k, JSON.stringify(v)); } catch {} },
};

let info = { file_types: [], folder_mode: false };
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
const OPTION_IDS = ["image_mode", "table_format", "front_matter", "page_markers", "chunks", "chunk_size", "ocr", "strip_header_footer", "describe_images"];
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
const typeIcon = name => { const t = typeOf(name); return `<span class="ftype ${t}">${icon(t)}</span>`; };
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

// ------------------------------------------------------------------ Start
async function init() {
  try { info = await api("api/info"); } catch {}
  for (const t of info.file_types) for (const e of t.extensions) EXT_TYPE[e] = t.id;
  const exts = info.file_types.flatMap(t => t.extensions);
  $("#file").accept = exts.join(",");
  $("#accepted").textContent = info.file_types.map(t => t.label).join(", ") + `. Bis ${info.max_upload_mb || 200} MB pro Datei.`;
  if (info.vision) $("#vision_info").textContent = `${info.vision.model} via ${info.vision.api === "ollama" ? "Ollama" : "OpenAI-API"}`;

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
  if (!info.folder_mode) {
    $("#folder-disabled").hidden = false;
    $("#folder-path").disabled = $("#browse").disabled = true;
  }

  const saved = store.get("options", {});
  for (const id of OPTION_IDS) {
    const el = $("#" + id);
    if (saved[id] === undefined) continue;
    if (el.type === "checkbox") el.checked = saved[id]; else el.value = saved[id];
  }
  for (const id of OPTION_IDS) $("#" + id).addEventListener("change", saveOptions);
  $("#chunks").addEventListener("change", syncChunkField);
  syncChunkField();

  setMode(store.get("mode", "upload"));
  const jobs = await loadHistory();
  const running = jobs.find(j => j.state === "running" || j.state === "queued");
  if (running) trackJob(running.id);
}

function saveOptions() {
  const o = {};
  for (const id of OPTION_IDS) { const el = $("#" + id); o[id] = el.type === "checkbox" ? el.checked : el.value; }
  store.set("options", o);
}
function syncChunkField() { $("#chunk-size-field").hidden = !$("#chunks").checked; }
function optionsForm(fd) {
  for (const id of OPTION_IDS) {
    const el = $("#" + id);
    fd.append(id, el.type === "checkbox" ? String(el.checked) : el.value);
  }
  if ($("#password").value) fd.append("password", $("#password").value);
}

// ------------------------------------------------------------------ Navigation
$$("[data-nav]").forEach(b => b.addEventListener("click", e => { e.preventDefault(); navigate(b.dataset.nav); }));
function navigate(view) {
  $$(".nav-item").forEach(b => b.classList.toggle("active", b.dataset.nav === view));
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
    btn.firstChild.textContent = files.length > 1 ? `${files.length} Dateien umwandeln` : "Umwandeln";
  } else {
    const todo = lastScan ? scanTodo(lastScan) : 0;
    btn.disabled = busy || todo === 0;
    btn.firstChild.textContent = todo > 0 ? `${todo} Datei${todo === 1 ? "" : "en"} umwandeln` : "Umwandeln";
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
function scanTodo(s) { return $("#only_new").checked ? s.new + s.outdated : s.total - s.foreign; }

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
    li.innerHTML = `<span class="ftype ${f.type || ""}">${icon(f.type || "file")}</span>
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
  const text = `${nDirs} Ordner und ${total} Datei${total === 1 ? "" : "en"}`;
  return total ? `${text}, davon <strong>${conv}${total > files.length ? "+" : ""} umwandelbar</strong>` : text;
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
      $("#results").append(renderJob(job));
      updateButton();
      if (mode === "folder") scheduleScan(0);
      loadHistory();
    }
  };
  poll();
}

function renderProgress(job) {
  const items = job.items;
  const toDo = items.filter(i => i.status !== "skipped").length;
  const doneNow = items.filter(i => ["done", "error", "cancelled"].includes(i.status)).length;
  const cur = items.find(i => i.status === "running");
  let frac = toDo ? doneNow / toDo : 1;
  if (cur && cur.progress[1]) frac += (cur.progress[0] / cur.progress[1]) / Math.max(toDo, 1);
  const pct = Math.min(100, Math.round(frac * 100));
  $("#bar-total").style.width = `${pct}%`;
  $("#progress-pct").textContent = `${pct} %`;
  $("#progress-title").textContent = job.state === "queued" ? "In Warteschlange" : "Umwandlung läuft";
  $("#progress-text").textContent = `${doneNow} von ${toDo} Datei${toDo === 1 ? "" : "en"}`;
  if (cur) {
    const [d, t] = cur.progress;
    $("#current").textContent = cur.filename + (t > 1 ? `, Seite ${Math.min(d + 1, t)} von ${t}` : "");
  } else $("#current").textContent = "";
}

// ------------------------------------------------------------------ Ergebnisse
function itemDetails(it) {
  if (it.status === "done") {
    const p = [];
    const n = (v, one, many) => `${v} ${v === 1 ? one : many}`;
    if (it.pages) p.push(it.filename.toLowerCase().endsWith(".pptx") ? n(it.pages, "Folie", "Folien") : n(it.pages, "Seite", "Seiten"));
    if (it.images) p.push(n(it.images, "Bild", "Bilder"));
    if (it.chunks) p.push(n(it.chunks, "Abschnitt", "Abschnitte"));
    if (it.seconds !== undefined) p.push(`${String(it.seconds).replace(".", ",")} s`);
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
  const counts = { done: 0, error: 0, skipped: 0, cancelled: 0 };
  job.items.forEach(i => counts[i.status] = (counts[i.status] || 0) + 1);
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
  if (counts.error || counts.cancelled) {
    const r = document.createElement("button");
    r.className = "btn";
    r.innerHTML = `${icon("refresh")}Fehlgeschlagene wiederholen`;
    r.onclick = () => retry(job.id, null, null);
    acts.append(r);
  }
  if (counts.error || job.items.some(i => (i.warnings || []).length)) {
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
    const parts = it.filename.split("/");
    const name = parts.pop();
    const dir = parts.join("/");
    const base = `api/jobs/${job.id}/items/${it.idx}`;
    const actions = it.status === "done" ? `
      <button class="icon-btn view" title="Ansehen" aria-label="Ansehen">${icon("eye")}</button>
      <a class="icon-btn" href="${base}/markdown?download=true" title="${esc(it.md_name)} herunterladen" aria-label="Markdown herunterladen">${icon("download")}</a>` : "";
    tr.innerHTML = `
      <td><div class="file-cell">${typeIcon(name)}<div class="fn"><strong>${esc(name)}</strong><span>${it.status === "done" || isFolder ? "→ " + esc((dir ? dir + "/" : "") + it.md_name) : ""}</span></div></div></td>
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
    if (view) view.onclick = () => openViewer(job, it);
    tbody.append(tr);
  }
  return panel;
}

// ------------------------------------------------------------------ Vorschau
const viewer = $("#viewer");
$("#viewer-close").onclick = () => viewer.close();
viewer.addEventListener("click", e => { if (e.target === viewer) viewer.close(); });
$$("#viewer .seg").forEach(b => b.onclick = () => {
  $$("#viewer .seg").forEach(x => x.classList.toggle("active", x === b));
  $("#viewer-preview").hidden = b.dataset.view !== "preview";
  $("#viewer-raw").hidden = b.dataset.view !== "raw";
});

function renderMarkdown(md, base, imagesRef) {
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
  md = md.replace(/^<!-- (Seite|Folie) (\d+) -->$/gm, (_, k, n) => `<div class="page-marker">${k} ${n}</div>`);
  // Nur Bildverweise ![…](ordner_images/…) auf den Bild-Endpunkt umbiegen, keine normalen Links
  const ref = imagesRef.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const src = md.replace(new RegExp(`(!\\[[^\\]]*\\]\\()${ref}/`, "g"), `$1${base}/images/`);
  return fm + DOMPurify.sanitize(marked.parse(src));
}

async function openViewer(job, it) {
  const base = `api/jobs/${job.id}/items/${it.idx}`;
  $("#viewer-title").textContent = it.md_name;
  $("#viewer-meta").textContent = it.filename;
  $("#viewer-dl").href = `${base}/markdown?download=true`;
  $("#viewer-preview").innerHTML = `<p class="subtle">Lade …</p>`;
  $("#viewer-raw").textContent = "";
  $$("#viewer .seg")[0].click();
  viewer.showModal();
  const md = await fetch(`${base}/markdown`).then(r => r.text());
  $("#viewer-raw").textContent = md;
  $("#viewer-preview").innerHTML = renderMarkdown(md, base, it.images_ref);
  $("#viewer-copy").onclick = async () => {
    try { await navigator.clipboard.writeText(md); toast("Markdown kopiert"); }
    catch { toast("Kopieren nicht möglich"); }
  };
  $(".viewer-body").scrollTop = 0;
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
