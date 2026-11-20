const $ = (s, el = document) => el.querySelector(s);
const fileInput = $("#file");
const drop = $("#drop");
const list = $("#filelist");
const btn = $("#convert");
const statusEl = $("#status");
const results = $("#results");
let files = [];

function renderFiles() {
  list.innerHTML = "";
  files.forEach((f, i) => {
    const li = document.createElement("li");
    li.textContent = `${f.name} (${(f.size / 1048576).toFixed(1)} MB)`;
    const x = document.createElement("button");
    x.textContent = "×";
    x.title = "Entfernen";
    x.onclick = () => { files.splice(i, 1); renderFiles(); };
    li.append(x);
    list.append(li);
  });
  btn.disabled = files.length === 0;
}

function addFiles(fl) {
  for (const f of fl) {
    if (f.type === "application/pdf" || f.name.toLowerCase().endsWith(".pdf")) files.push(f);
  }
  renderFiles();
}

fileInput.onchange = () => { addFiles(fileInput.files); fileInput.value = ""; };
["dragenter", "dragover"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", e => addFiles(e.dataTransfer.files));

fetch("api/info").then(r => r.json()).then(info => {
  $("#vision_info").textContent = `(${info.vision.model} via ${info.vision.api} @ ${info.vision.url})`;
}).catch(() => {});

function setStatus(text, busy = false) {
  statusEl.textContent = text;
  statusEl.classList.toggle("busy", busy);
}

btn.onclick = async () => {
  const fd = new FormData();
  files.forEach(f => fd.append("files", f));
  fd.append("image_mode", $("#image_mode").value);
  for (const id of ["ocr", "strip_header_footer", "page_separators", "describe_images"]) {
    fd.append(id, $("#" + id).checked ? "true" : "false");
  }
  btn.disabled = true;
  const t0 = performance.now();
  setStatus(`Wandle ${files.length} Datei(en) um … das kann bei großen oder gescannten PDFs etwas dauern.`, true);
  try {
    const res = await fetch("api/convert", { method: "POST", body: fd });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || res.statusText);
    showResults(data);
    const ok = data.documents.filter(d => !d.error).length;
    setStatus(`Fertig: ${ok} von ${data.documents.length} Datei(en) umgewandelt in ${((performance.now() - t0) / 1000).toFixed(1)} s.`);
    files = [];
    renderFiles();
  } catch (err) {
    setStatus("Fehler: " + err.message);
    btn.disabled = files.length === 0;
  }
};

function showResults(data) {
  results.innerHTML = "";
  const okDocs = data.documents.filter(d => !d.error);
  const head = document.createElement("div");
  head.className = "results-head";
  head.innerHTML = `<h2>Ergebnisse</h2>`;
  if (okDocs.length > 1) {
    const all = document.createElement("a");
    all.className = "btn";
    all.textContent = "Alle als ZIP herunterladen";
    all.href = `api/jobs/${data.job_id}/download`;
    head.append(all);
  }
  results.append(head);

  for (const doc of data.documents) {
    const el = $("#doc-tpl").content.firstElementChild.cloneNode(true);
    $(".doc-title", el).textContent = doc.filename;
    const warn = $(".warnings", el);
    if (doc.error) {
      const li = document.createElement("li");
      li.className = "error";
      li.textContent = doc.error;
      warn.append(li);
      $(".actions", el).remove();
      $(".tabs", el).remove();
      el.querySelectorAll(".view").forEach(v => v.remove());
      results.append(el);
      continue;
    }
    const metaParts = [`${doc.pages} Seite(n)`, `${doc.images.length} Bild(er)`, `${doc.markdown.length.toLocaleString("de")} Zeichen`, `${doc.seconds} s`];
    if (doc.saved_to) metaParts.push(`gespeichert in ${doc.saved_to}`);
    $(".meta", el).textContent = metaParts.join(" · ");
    for (const w of doc.warnings) {
      const li = document.createElement("li");
      li.textContent = w;
      warn.append(li);
    }
    const base = `api/jobs/${data.job_id}/${encodeURIComponent(doc.id)}`;
    $(".dl-md", el).href = `${base}/markdown`;
    const zip = $(".dl-zip", el);
    if (doc.images.length) zip.href = `api/jobs/${data.job_id}/download?doc=${encodeURIComponent(doc.id)}`;
    else zip.remove();

    $(".copy", el).onclick = async e => {
      await navigator.clipboard.writeText(doc.markdown);
      e.target.textContent = "Kopiert ✓";
      setTimeout(() => (e.target.textContent = "Kopieren"), 1500);
    };

    $(".raw", el).textContent = doc.markdown;
    // Bildpfade für die Vorschau auf den Server umbiegen
    const previewMd = doc.markdown.replace(/\]\(images\//g, `](${base}/images/`);
    $(".preview", el).innerHTML = DOMPurify.sanitize(marked.parse(previewMd));

    el.querySelectorAll(".tab").forEach(tab => tab.onclick = () => {
      el.querySelectorAll(".tab").forEach(t => t.classList.toggle("active", t === tab));
      $(".preview", el).hidden = tab.dataset.view !== "preview";
      $(".raw", el).hidden = tab.dataset.view !== "raw";
    });
    results.append(el);
  }
}
