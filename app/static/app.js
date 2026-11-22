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
const statusEl = $("#status");
const STATUS = {
  pending: ["Wartet", "·"], running: ["Läuft", "⟳"], done: ["Fertig", "✓"],
  error: ["Fehler", "✗"], skipped: ["Übersprungen", "–"], cancelled: ["Abgebrochen", "■"],
};
const OPTION_IDS = ["image_mode", "table_format", "front_matter", "page_markers", "chunks", "chunk_size", "ocr", "strip_header_footer", "describe_images"];

function setStatus(text, busy = false) {
  statusEl.textContent = text;
  statusEl.classList.toggle("busy", busy);
}
function esc(s) { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; }
async function api(url, opts) {
  const res = await fetch(url, opts);
  const isJson = (res.headers.get("content-type") || "").includes("json");
  const data = isJson ? await res.json() : await res.text();
  if (!res.ok) throw new Error((data && data.detail) || res.statusText);
  return data;
}

// ------------------------------------------------------------------ Start
async function init() {
  try { info = await api("api/info"); } catch {}
  const exts = info.file_types.flatMap(t => t.extensions);
  $("#file").accept = exts.join(",");
  $("#accepted").textContent = "Unterstützt: " + exts.join(", ");
  $("#vision_info").textContent = info.vision ? `(${info.vision.model} via ${info.vision.api})` : "";

  const savedTypes = store.get("types", ["pdf", "word", "powerpoint"]);
  $("#types").innerHTML = info.file_types.map(t => `
    <label class="chip"><input type="checkbox" value="${t.id}" ${savedTypes.includes(t.id) ? "checked" : ""}>
    <span>${esc(t.label)} <small>${esc(t.extensions.join(" "))}</small></span></label>`).join("");
  $$("#types input").forEach(i => i.onchange = () => { store.set("types", selectedTypes()); scheduleScan(); });

  $("#folder-path").value = store.get("folder", "");
  if (!info.folder_mode) {
    $("#folder-disabled").hidden = false;
    $("#folder-path").disabled = $("#browse").disabled = true;
  }

  // Optionen merken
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
  loadHistory();
  // laufenden Job nach Neuladen weiterverfolgen
  const running = (await api("api/jobs").catch(() => [])).find(j => j.state === "running" || j.state === "queued");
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

// ------------------------------------------------------------------ Modi
$$(".mode").forEach(b => b.onclick = () => setMode(b.dataset.mode));
function setMode(m) {
  mode = m;
  store.set("mode", m);
  $$(".mode").forEach(b => b.classList.toggle("active", b.dataset.mode === m));
  $("#panel-upload").hidden = m !== "upload";
  $("#panel-folder").hidden = m !== "folder";
  if (m === "folder") scheduleScan(0);
  updateButton();
}
function updateButton() {
  btn.disabled = mode === "upload" ? files.length === 0 : !(lastScan && lastScan.total > 0);
}

// ------------------------------------------------------------------ Upload
const drop = $("#drop");
function renderFiles() {
  const list = $("#filelist");
  list.innerHTML = "";
  files.forEach((f, i) => {
    const li = document.createElement("li");
    li.textContent = `${f.name} (${(f.size / 1048576).toFixed(1)} MB)`;
    const x = document.createElement("button");
    x.textContent = "×"; x.title = "Entfernen";
    x.onclick = () => { files.splice(i, 1); renderFiles(); };
    li.append(x);
    list.append(li);
  });
  updateButton();
}
function addFiles(fl) {
  const exts = info.file_types.flatMap(t => t.extensions);
  const rejected = [];
  for (const f of fl) {
    const ext = "." + f.name.split(".").pop().toLowerCase();
    if (exts.includes(ext)) files.push(f); else rejected.push(f.name);
  }
  renderFiles();
  if (rejected.length) setStatus("Nicht unterstützt: " + rejected.join(", "));
}
$("#file").onchange = e => { addFiles(e.target.files); e.target.value = ""; };
["dragenter", "dragover"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", e => addFiles(e.dataTransfer.files));

// ------------------------------------------------------------------ Ordner
function selectedTypes() { return $$("#types input:checked").map(i => i.value); }
$("#folder-path").addEventListener("input", () => scheduleScan());
$("#recursive").onchange = () => scheduleScan(0);
$("#only_new").onchange = () => renderScan();

function scheduleScan(delay = 500) {
  clearTimeout(scanTimer);
  scanTimer = setTimeout(runScan, delay);
}
async function runScan() {
  const path = $("#folder-path").value.trim();
  lastScan = null;
  updateButton();
  const out = $("#scan-result");
  if (!path || mode !== "folder") { out.textContent = ""; return; }
  const types = selectedTypes();
  if (!types.length) { out.innerHTML = `<span class="err">Bitte mindestens einen Dateityp wählen.</span>`; return; }
  out.innerHTML = `<span class="muted">Suche Dateien …</span>`;
  try {
    const q = new URLSearchParams({ path, types: types.join(","), recursive: $("#recursive").checked });
    lastScan = await api("api/scan?" + q);
    store.set("folder", path);
    renderScan();
  } catch (err) {
    out.innerHTML = `<span class="err">${esc(err.message)}</span>`;
  }
  updateButton();
}
function renderScan() {
  const s = lastScan;
  if (!s) return;
  const labels = Object.fromEntries(info.file_types.map(t => [t.id, t.label]));
  const parts = Object.entries(s.by_type).map(([t, n]) => `${n} ${labels[t] || t}`);
  const todo = $("#only_new").checked ? s.new + s.outdated : s.total - s.foreign;
  let html = `<strong>${s.total} Datei(en) gefunden</strong>${parts.length ? " (" + parts.join(", ") + ")" : ""}.`;
  if (s.total) {
    html += ` Werden umgewandelt: <strong>${todo}</strong>`;
    const extra = [];
    if (s.current) extra.push(`${s.current} bereits aktuell`);
    if (s.outdated) extra.push(`${s.outdated} geändert`);
    if (s.foreign) extra.push(`${s.foreign} mit eigener .md-Datei (wird nicht überschrieben)`);
    if (extra.length) html += ` · ${extra.join(" · ")}`;
  }
  $("#scan-result").innerHTML = html;
}

// Ordner-Browser
const dlg = $("#browser");
let browsePath = null;
$("#browse").onclick = async () => {
  await browse($("#folder-path").value.trim() || null);
  dlg.showModal();
};
$("#up").onclick = () => browsePath && browse(dlg.dataset.parent || null);
$("#choose").onclick = e => {
  if (!browsePath) { e.preventDefault(); return; }
  $("#folder-path").value = browsePath;
  scheduleScan(0);
};
async function browse(path) {
  let data;
  try {
    data = await api("api/fs" + (path ? "?path=" + encodeURIComponent(path) : ""));
  } catch (err) {
    data = await api("api/fs");
    setStatus(err.message);
  }
  browsePath = data.path;
  dlg.dataset.parent = data.parent || "";
  $("#up").disabled = !data.parent;
  $("#choose").disabled = !data.path;
  $("#browser-path").textContent = data.path || "Bitte einen Startpunkt wählen";
  $("#locations").innerHTML = "";
  for (const loc of data.locations) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "chip-btn"; b.textContent = loc.name; b.title = loc.path;
    b.onclick = () => browse(loc.path);
    $("#locations").append(b);
  }
  const ul = $("#dirs");
  ul.innerHTML = data.path && !data.dirs.length ? `<li class="muted">Keine Unterordner</li>` : "";
  for (const d of data.dirs) {
    const li = document.createElement("li");
    const b = document.createElement("button");
    b.type = "button"; b.textContent = "📁 " + d.name;
    b.onclick = () => browse(d.path);
    li.append(b);
    ul.append(li);
  }
}

// ------------------------------------------------------------------ Start
btn.onclick = async () => {
  btn.disabled = true;
  const fd = new FormData();
  optionsForm(fd);
  try {
    let res;
    if (mode === "upload") {
      files.forEach(f => fd.append("files", f));
      setStatus(`Lade ${files.length} Datei(en) hoch …`, true);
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
    setStatus("Fehler: " + err.message);
    updateButton();
  }
};

// ------------------------------------------------------------------ Fortschritt
function trackJob(id) {
  clearTimeout(pollTimer);
  $("#results").innerHTML = "";
  const box = $("#progress");
  box.hidden = false;
  $("#cancel").hidden = false;
  $("#cancel").disabled = false;
  $("#cancel").onclick = async () => {
    $("#cancel").disabled = true;
    await api(`api/jobs/${id}/cancel`, { method: "POST" }).catch(() => {});
  };
  const poll = async () => {
    let job;
    try { job = await api(`api/jobs/${id}`); } catch (err) { setStatus(err.message); box.hidden = true; return; }
    renderProgress(job);
    if (job.state === "queued" || job.state === "running") {
      pollTimer = setTimeout(poll, 700);
    } else {
      box.hidden = true;
      updateButton();
      showJob(job);
      loadHistory();
    }
  };
  poll();
}

function renderProgress(job) {
  const items = job.items;
  const finished = items.filter(i => !["pending", "running"].includes(i.status)).length;
  const toDo = items.filter(i => i.status !== "skipped").length;
  const doneNow = items.filter(i => ["done", "error", "cancelled"].includes(i.status)).length;
  const cur = items.find(i => i.status === "running");
  let frac = toDo ? doneNow / toDo : 1;
  if (cur && cur.progress[1]) frac += (cur.progress[0] / cur.progress[1]) / Math.max(toDo, 1);
  $("#bar-total").style.width = `${Math.round(frac * 100)}%`;
  $("#progress-title").textContent = job.state === "queued" ? "Wartet …" : "Umwandlung läuft";
  $("#progress-text").textContent = `${doneNow} von ${toDo} Datei(en) erledigt` + (finished - doneNow ? ` · ${finished - doneNow} übersprungen` : "");
  if (cur) {
    const [d, t] = cur.progress;
    $("#current").textContent = `${cur.filename}` + (t > 1 ? ` – Seite ${d} von ${t}` : "");
    $("#bar-current").style.width = t ? `${Math.round((d / t) * 100)}%` : "0%";
  } else {
    $("#current").textContent = "";
    $("#bar-current").style.width = "0%";
  }
}

// ------------------------------------------------------------------ Ergebnisse
function metaLine(it) {
  const p = [];
  if (it.pages) p.push(`${it.pages} Seite(n)`);
  if (it.images) p.push(`${it.images} Bild(er)`);
  if (it.chunks) p.push(`${it.chunks} Abschnitte`);
  if (it.chars) p.push(`${it.chars.toLocaleString("de")} Zeichen`);
  if (it.seconds !== undefined) p.push(`${it.seconds} s`);
  return p.join(" · ");
}

function renderPreview(md, base, imagesRef) {
  let fm = "";
  const m = md.match(/^---\n([\s\S]*?)\n---\n/);
  if (m) {
    const rows = m[1].split("\n").map(l => {
      const i = l.indexOf(":");
      if (i < 0) return "";
      let v = l.slice(i + 1).trim();
      try { v = JSON.parse(v); } catch {}
      return `<tr><th>${esc(l.slice(0, i))}</th><td>${esc(String(v))}</td></tr>`;
    }).join("");
    fm = `<table class="fm">${rows}</table>`;
    md = md.slice(m[0].length);
  }
  const src = md.split(`](${imagesRef}/`).join(`](${base}/images/`);
  return fm + DOMPurify.sanitize(marked.parse(src));
}

async function retry(jobId, idx, password) {
  const fd = new FormData();
  if (idx !== null && idx !== undefined) fd.append("idx", idx);
  if (password) fd.append("password", password);
  await api(`api/jobs/${jobId}/retry`, { method: "POST", body: fd });
  trackJob(jobId);
}

function showJob(job) {
  const results = $("#results");
  results.innerHTML = "";
  const counts = {};
  job.items.forEach(i => counts[i.status] = (counts[i.status] || 0) + 1);
  const head = document.createElement("div");
  head.className = "results-head";
  const summary = Object.entries(counts).map(([s, n]) => `${n} ${STATUS[s]?.[0] || s}`).join(" · ");
  head.innerHTML = `<div><h2>${job.kind === "folder" ? "Ordner: " : "Ergebnisse: "}${esc(job.title)}</h2><p class="meta">${esc(job.created.replace("T", " "))} · ${esc(summary)}</p></div>`;
  const acts = document.createElement("div");
  acts.className = "actions";
  if (job.kind === "upload" && counts.done > 1) {
    acts.innerHTML += `<a class="btn" href="api/jobs/${job.id}/download">Alle als ZIP</a>`;
  }
  if (counts.error || counts.cancelled) {
    const r = document.createElement("button");
    r.textContent = "Fehlgeschlagene erneut versuchen";
    r.onclick = () => retry(job.id, null, null);
    acts.append(r);
  }
  head.append(acts);
  results.append(head);

  if (job.kind === "folder") return showFolderJob(job);
  for (const it of job.items) results.append(docCard(job, it));
}

function docCard(job, it) {
  const el = $("#doc-tpl").content.firstElementChild.cloneNode(true);
  const base = `api/jobs/${job.id}/items/${it.idx}`;
  $(".doc-title", el).textContent = it.filename;
  const warn = $(".warnings", el);
  for (const w of it.warnings || []) warn.insertAdjacentHTML("beforeend", `<li>${esc(w)}</li>`);
  if (it.status !== "done") {
    warn.insertAdjacentHTML("beforeend", `<li class="error">${esc(it.error || STATUS[it.status]?.[0] || it.status)}</li>`);
    $(".actions", el).remove();
    $(".tabs", el).remove();
    $$(".view", el).forEach(v => v.remove());
    if (it.needs_password) {
      const f = $(".pw-retry", el);
      f.hidden = false;
      f.onsubmit = e => { e.preventDefault(); retry(job.id, it.idx, $("input", f).value); };
    }
    return el;
  }
  $(".meta", el).textContent = metaLine(it);
  $(".dl-md", el).href = `${base}/markdown?download=true`;
  if (it.images) $(".dl-zip", el).href = `api/jobs/${job.id}/download?idx=${it.idx}`; else $(".dl-zip", el).remove();
  if (it.chunks) $(".dl-chunks", el).href = `${base}/chunks`; else $(".dl-chunks", el).remove();
  const preview = $(".preview", el);
  preview.innerHTML = `<p class="muted">Lade Vorschau …</p>`;
  fetch(`${base}/markdown`).then(r => r.text()).then(md => {
    $(".raw", el).textContent = md;
    preview.innerHTML = renderPreview(md, base, it.images_ref);
    $(".copy", el).onclick = async e => {
      await navigator.clipboard.writeText(md);
      e.target.textContent = "Kopiert ✓";
      setTimeout(() => (e.target.textContent = "Kopieren"), 1500);
    };
  });
  $$(".tab", el).forEach(tab => tab.onclick = () => {
    $$(".tab", el).forEach(t => t.classList.toggle("active", t === tab));
    $(".preview", el).hidden = tab.dataset.view !== "preview";
    $(".raw", el).hidden = tab.dataset.view !== "raw";
  });
  return el;
}

function showFolderJob(job) {
  const card = document.createElement("article");
  card.className = "card";
  card.innerHTML = `<p class="note">Die Markdown-Dateien liegen jeweils neben den Originalen in <code>${esc(job.root)}</code>.</p>
    <div class="filter"><label class="check"><input type="checkbox" class="only-problems"> <span>Nur Fehler anzeigen</span></label></div>
    <div class="table-wrap"><table class="items"><thead><tr><th></th><th>Datei</th><th>Ergebnis</th><th>Details</th></tr></thead><tbody></tbody></table></div>`;
  const tbody = $("tbody", card);
  for (const it of job.items) {
    const tr = document.createElement("tr");
    tr.className = "st-" + it.status;
    const [label, icon] = STATUS[it.status] || [it.status, "?"];
    const detail = it.status === "done" ? metaLine(it) : (it.error || it.reason || label);
    tr.innerHTML = `<td class="icon" title="${esc(label)}">${icon}</td><td class="path">${esc(it.filename)}</td>
      <td>${it.status === "done" ? `<a href="#" class="open">${esc(it.md_name)}</a>` : esc(it.md_name)}</td><td class="detail">${esc(detail)}</td>`;
    if (it.warnings?.length) $(".detail", tr).title = it.warnings.join("\n");
    if (it.needs_password) {
      const f = document.createElement("form");
      f.className = "pw-inline";
      f.innerHTML = `<input type="password" placeholder="Passwort" required><button class="small">Erneut</button>`;
      f.onsubmit = e => { e.preventDefault(); retry(job.id, it.idx, $("input", f).value); };
      $(".detail", tr).append(f);
    }
    const open = $(".open", tr);
    if (open) open.onclick = e => {
      e.preventDefault();
      const existing = tr.nextElementSibling?.classList.contains("preview-row") ? tr.nextElementSibling : null;
      if (existing) { existing.remove(); return; }
      const row = document.createElement("tr");
      row.className = "preview-row";
      row.innerHTML = `<td colspan="4"></td>`;
      row.firstChild.append(docCard(job, it));
      tr.after(row);
    };
    tbody.append(tr);
  }
  $(".only-problems", card).onchange = e => {
    $$("tbody tr", card).forEach(tr => {
      if (tr.classList.contains("preview-row")) return;
      tr.hidden = e.target.checked && !tr.classList.contains("st-error");
    });
  };
  $("#results").append(card);
}

// ------------------------------------------------------------------ Verlauf
$("#history-refresh").onclick = loadHistory;
async function loadHistory() {
  const ul = $("#history");
  let jobs = [];
  try { jobs = await api("api/jobs"); } catch {}
  ul.innerHTML = jobs.length ? "" : `<li class="muted">Noch keine Umwandlungen.</li>`;
  for (const j of jobs) {
    const li = document.createElement("li");
    const c = j.counts;
    const parts = [];
    if (c.done) parts.push(`${c.done} fertig`);
    if (c.error) parts.push(`${c.error} Fehler`);
    if (c.skipped) parts.push(`${c.skipped} übersprungen`);
    if (c.cancelled) parts.push(`${c.cancelled} abgebrochen`);
    if (c.pending || c.running) parts.push("läuft");
    li.innerHTML = `<button class="h-open"><span class="badge">${j.kind === "folder" ? "Ordner" : "Upload"}</span>
      <span class="h-title">${esc(j.title)}</span><span class="meta">${esc(j.created.replace("T", " ").slice(0, 16))} · ${esc(parts.join(", "))}</span></button>
      <button class="h-del small" title="Aus Verlauf entfernen${j.kind === "upload" ? " (inkl. Ergebnissen)" : ""}">✕</button>`;
    $(".h-open", li).onclick = async () => {
      const job = await api(`api/jobs/${j.id}`);
      if (job.state === "running" || job.state === "queued") trackJob(j.id); else showJob(job);
      $("#results").scrollIntoView({ behavior: "smooth" });
    };
    $(".h-del", li).onclick = async () => {
      await api(`api/jobs/${j.id}`, { method: "DELETE" }).catch(() => {});
      loadHistory();
    };
    ul.append(li);
  }
}

init();
