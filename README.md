<div align="center">

<img src="packaging/icon-256.png" alt="pdf2md" width="96">

# pdf2md

**Dokumente zu sauberem Markdown – für lokale LLMs und RAG. Komplett offline.**

PDF · Word · PowerPoint · Excel · HTML · E-Mail → Markdown mit Metadaten, Seitenmarkierungen und RAG-Abschnitten

[![Release](https://img.shields.io/github/v/release/endofpen/pdf2md?label=Release)](https://github.com/endofpen/pdf2md/releases/latest)
[![Offline-Paket](https://github.com/endofpen/pdf2md/actions/workflows/offline-packages.yml/badge.svg)](https://github.com/endofpen/pdf2md/actions/workflows/offline-packages.yml)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](#macos--linux)
[![Lizenz](https://img.shields.io/badge/Lizenz-AGPL--3.0-blue)](LICENSE)

[**Herunterladen**](https://github.com/endofpen/pdf2md/releases/latest) ·
[Schnellstart](#schnellstart) ·
[Funktionen](#funktionen) ·
[Ausgabe](#ausgabe) ·
[Vision-Modell](#vision-modell-bilder-beschreiben-und-scans-lesen) ·
[Konfiguration](#konfiguration)

<img src="docs/screenshot.png" alt="Screenshot der pdf2md-Oberfläche" width="900">

</div>

## Warum pdf2md?

Lokale LLMs wie **Ollama, LM Studio, Open WebUI, AnythingLLM oder GPT4All** arbeiten am besten mit
sauberem Text. pdf2md macht aus deinen Dokumenten genau das: gut strukturiertes Markdown mit
Überschriften, Tabellen, Bildern und Quellenangaben – lokal auf deinem Rechner, ohne Cloud und
ohne dass ein Dokument den Rechner verlässt.

## Schnellstart

### Windows – ohne Installation

1. **[`pdf2md-offline-windows-x64.zip`](https://github.com/endofpen/pdf2md/releases/latest/download/pdf2md-offline-windows-x64.zip)** herunterladen
2. Entpacken (Rechtsklick → *Alle extrahieren*)
3. **`pdf2md\start.bat`** doppelklicken

pdf2md öffnet sich im Browser auf <http://localhost:8000>. Die ZIP bringt ein eigenes Python und
alle Abhängigkeiten mit: **kein Internet, keine Installation, keine Administratorrechte** – läuft
auch vom USB-Stick. Beenden durch Schließen des Konsolenfensters.

> [!NOTE]
> `start.bat` ist nicht signiert. Warnt Windows SmartScreen: *Weitere Informationen → Trotzdem
> ausführen*. Ist das vom Administrator gesperrt, vor dem Entpacken in PowerShell
> `Unblock-File "$env:USERPROFILE\Downloads\pdf2md-offline-windows-x64.zip"` ausführen.

### macOS / Linux

```bash
git clone https://github.com/endofpen/pdf2md.git   # oder „Code → Download ZIP“
cd pdf2md
./start.sh
```

Braucht beim ersten Start **Python 3.11+** (oder [uv](https://docs.astral.sh/uv/)) und Internet;
danach läuft pdf2md offline. Offline-Pakete für Linux und macOS lassen sich selbst bauen, siehe
**[OFFLINE.md](OFFLINE.md)**.

<details>
<summary><b>Weitere Startarten: Quellcode unter Windows, Docker, Kommandozeile</b></summary>

#### Aus dem Quellcode (Windows)

Mit installiertem Python 3.11+: `start.bat` im Repo doppelklicken. Beim ersten Start wird eine
virtuelle Umgebung eingerichtet (Internet nötig).

#### Docker

In `docker-compose.yml` den Ordner mit deinen Dokumenten eintragen (Standard: `./dokumente`), dann:

```bash
docker compose up -d
```

Im Ordner-Modus der Oberfläche `/dokumente` wählen – die Markdown-Dateien erscheinen direkt neben
deinen Originalen. Ein Offline-Image baut `python scripts/build_offline.py --only-docker`.

#### Kommandozeile

```bash
# ganzen Ordner umwandeln, Markdown neben die Originale (nur neue/geänderte Dateien)
python -m app.cli ~/Dokumente --types pdf,word,powerpoint --chunks

# alle Formate, alles neu
python -m app.cli /daten/handbuecher --types all --force

# einzelne Dateien in einen Ausgabeordner
python -m app.cli bericht.pdf folien.pptx -o ausgabe/
```

Im Offline-Paket statt `python` das mitgelieferte nutzen: `python\python.exe -m app.cli …`
(Linux/macOS: `python/bin/python3 -m app.cli …`). Alle Optionen: `--help`.

</details>

## Funktionen

| Funktion | Was sie bringt |
|---|---|
| 📂 **Ganze Ordner** | Inkl. Unterordnern; das Markdown landet neben dem Original (`bericht.pdf` → `bericht.md`). Bereits umgewandelte Dateien werden übersprungen, eigene `.md`-Dateien nie überschrieben. |
| ⬆️ **Dateien hochladen** | Mehrere auf einmal, Vorschau, Download als `.md` oder `.zip`. |
| 📄 **Viele Formate** | PDF, Word (`.docx`), PowerPoint (`.pptx`), Excel (`.xlsx`, `.xls`), HTML, E-Mail (`.eml` inkl. Anhängen, Outlook `.msg`). |
| 🔍 **OCR** | Gescannte Seiten und Text in Bildern per RapidOCR – ohne Zusatzinstallation. |
| 🧭 **Layout-Erkennung** | Mehrspaltige Seiten in der richtigen Reihenfolge, Tabellen auch ohne Linien und auf Scans (PyMuPDF). |
| 👁️ **Vision-Modell** *(optional)* | Liest Scans samt Tabellen, Formeln und Handschrift und beschreibt Bilder – lokal mit Ollama oder über einen eigenen Server. |
| ↔️ **Original daneben** | Bei PDFs links die Original-Seite, rechts das Markdown, beide scrollen mit. |
| ✏️ **Markdown bearbeiten** | Fehler direkt in der Vorschau korrigieren und speichern; Download, ZIP und RAG-Abschnitte übernehmen den korrigierten Stand. |
| 🧩 **Für RAG gemacht** | YAML-Metadaten (Titel, Autor, Datum, Quelle), Seitenmarkierungen `<!-- Seite 12 -->`, Abschnitte als `.chunks.jsonl` mit Überschriften-Pfad und Seiten. |
| 🖼️ **Bilder & Tabellen** | Bilder als Dateien, Base64 oder weggelassen; Tabellen als Markdown oder HTML. |
| 🔒 **Passwortgeschützte PDFs** | Passwort angeben oder nachträglich eingeben und erneut versuchen. |
| 📊 **Fortschritt & Verlauf** | Fortschritt pro Seite, Abbrechen, Verlauf bleibt nach Neustart erhalten. |
| 🐞 **Fehlerbericht** | Ein Klick erzeugt eine Markdown-Datei mit Umgebung, Versionen und Traceback – ohne Dokumentinhalte und Passwörter. Einfach an ein [Issue](https://github.com/endofpen/pdf2md/issues/new) hängen. |
| 🌓 **Hell & dunkel** | Hell, dunkel oder wie das System. |

## Ausgabe

Für `bericht.pdf`:

```
bericht.pdf
bericht.md              ← Markdown
bericht_images/         ← Bilder (bild-001.png, …)
bericht.chunks.jsonl    ← Abschnitte für RAG (optional)
```

Liegen `bericht.pdf` und `bericht.docx` im selben Ordner, heißen die Ergebnisse
`bericht.pdf.md` und `bericht.docx.md`.

```markdown
---
title: "Jahresbericht 2024"
author: "Max Muster"
created: "2024-03-01"
source: "bericht.pdf"
source_type: "pdf"
pages: 12
converted: "2026-11-22T10:15:00"
converter: "pdf2md"
---

<!-- Seite 1 -->

# Jahresbericht 2024
…
```

Eine Zeile in `bericht.chunks.jsonl`:

```json
{"id": "bericht.pdf#4", "source": "bericht.pdf", "chunk": 4, "headings": ["Finanzen", "Umsatz"], "page_start": 5, "page_end": 6, "text": "## Umsatz\n\n…"}
```

### Tipps für LLM-Nutzung

- **Bilder als Dateien** ist der beste Standard; Base64-Einbettung bläht Dateien stark auf.
- Text-LLMs können Bilder nicht lesen – für Diagramme und Fotos die **Bildbeschreibung** aktivieren.
- **Abschnitte (JSONL)** sind für eigene RAG-Pipelines gedacht; Open WebUI oder AnythingLLM lesen
  die `.md`-Dateien direkt und teilen selbst.
- **Kopf-/Fußzeilen entfernen** reduziert Rauschen, kann bei ungewöhnlichen Layouts aber echten Inhalt erwischen.

## Vision-Modell: Bilder beschreiben und Scans lesen

Ein Vision-Modell kann zwei Dinge übernehmen, beide unter **Optionen**:

- **Bilder beschreiben:** Unter jedem Bild landet ein Block `> **Bildbeschreibung:** …`.
- **Texterkennung → Gelesen von:** *Vision-Modell, nur Scans* schickt gescannte Seiten als Bild ans
  Modell, das sie als Markdown abliest (Spalten, Tabellen, Formeln als LaTeX, Handschrift).
  *Vision-Modell, alle Seiten* macht das für jede Seite. Antwortet das Modell nicht, liest die
  eingebaute Texterkennung weiter. Nur für PDFs.

**Lokal mit Ollama** (Standard): Ollama installieren, ein Vision-Modell laden
(`ollama pull qwen2.5vl:7b`), fertig.

**Auf einem Server** (Firma, Rechenzentrum, Cloud): Alles mit OpenAI-kompatibler API funktioniert –
vLLM, NVIDIA NIM, LiteLLM, Open WebUI, LM Studio, llama.cpp und die meisten Firmen-Gateways.
Unter **Optionen → Modelle verwalten** Adresse (meist auf `/v1` endend), Modellname und ggf.
API-Schlüssel eintragen; **Verbindung testen** schickt ein Testbild und zeigt die Antwort.

> [!WARNING]
> Mit einem Server-Modell verlassen die Bilder den Rechner. Für vertrauliche Dokumente nur Server
> im eigenen Netz verwenden.

<details>
<summary><b>Details: Speicherort, API-Schlüssel, feste Vorgabe, Kommandozeile</b></summary>

- Gespeichert wird in `vision-models.json` im Einstellungsordner (Windows `%APPDATA%\pdf2md`,
  macOS `~/Library/Application Support/pdf2md`, Linux `~/.config/pdf2md`, änderbar mit `CONFIG_DIR`).
  Ein neues Offline-Paket übernimmt die Modelle also.
- Der API-Schlüssel wird als `Authorization: Bearer …` gesendet und nie wieder angezeigt, auch nicht
  im Protokoll oder Fehlerbericht. Wer die Adresse eines Modells ändert, muss den Schlüssel neu
  eingeben, damit er nie unbemerkt an einen anderen Server geht.
- Anlegen, ändern und testen geht nur, wenn pdf2md lokal läuft (`HOST=127.0.0.1`). Im
  Netzwerk-Betrieb sind die Modelle nur auswählbar; `VISION_SETTINGS=on` hebt das auf.
- Denk-Abschnitte von Reasoning-Modellen (`<think>…</think>`) werden aus der Antwort entfernt.
- **Konfiguration mitnehmen:** Im Modell-Dialog unter *Konfiguration* lassen sich alle Modelle als
  JSON-Datei **exportieren** und auf einem anderen Rechner **importieren**. API-Schlüssel kommen nur
  mit, wenn *API-Schlüssel mitexportieren* eingeschaltet ist (dann stehen sie im Klartext in der Datei).
  Ohne Schlüssel erinnert der Import daran, sie nachzutragen. Gleichnamige Modelle werden aktualisiert;
  ein vorhandener Schlüssel bleibt, solange die Adresse gleich bleibt.
- **Firmen-Proxy:** pdf2md nutzt wie jedes Python-Programm den Proxy aus den Systemeinstellungen
  bzw. `HTTPS_PROXY`. Erreicht der Proxy einen internen Server nicht (Meldung „HTTP 502 vom Proxy …,
  nicht vom Modell-Server“), beim Modell **„Ohne Proxy verbinden“** einschalten.
- Kommandozeile: `python -m app.cli bericht.pdf --describe-images --vision-model "Nemotron Firma"`,
  Scans per Modell lesen: `--ocr-engine vision` (oder `vision_all` für jede Seite).

Ein Modell lässt sich auch fest in **`pdf2md.env`** neben `start.bat`/`start.sh` eintragen
(Vorlage: [`pdf2md.env.example`](pdf2md.env.example)), etwa für Docker oder eine zentrale Vorgabe.
Es erscheint dann als erstes Modell in der Liste:

```ini
VISION_URL=https://llm.example.com/v1
VISION_MODEL=nemotron-vlm
VISION_API_KEY=dein-schluessel
```

</details>

## Konfiguration

Alle Einstellungen gehen als Umgebungsvariable oder als Zeile `NAME=Wert` in der Datei
`pdf2md.env` neben `start.bat`/`start.sh`. Umgebungsvariablen haben Vorrang; eine andere Datei
lässt sich mit `PDF2MD_ENV=/pfad/zur/datei` angeben.

<details>
<summary><b>Alle Einstellungen</b></summary>

| Variable | Standard | Bedeutung |
|---|---|---|
| `PORT` | `8000` | Port der Web-App |
| `HOST` | `127.0.0.1` | `0.0.0.0` für Zugriff aus dem Netzwerk |
| `FOLDER_ROOTS` | – | Erlaubte Ordner für den Ordner-Modus (mehrere mit `:` bzw. `;` unter Windows). Pflicht, wenn `HOST` nicht lokal ist |
| `FOLDER_MODE` | an | `off` schaltet den Ordner-Modus ab |
| `ALLOWED_HOSTS` | – | Zusätzliche Namen, unter denen die App aufgerufen wird, kommagetrennt (z. B. `nas.local`). localhost und IP-Adressen gehen immer. `*` erlaubt alle Namen |
| `OUTPUT_DIR` | – | Upload-Ergebnisse zusätzlich in diesen Ordner schreiben |
| `MAX_UPLOAD_MB` | `200` | Maximale Dateigröße beim Upload |
| `JOB_TTL_MINUTES` | `10080` (7 Tage) | Verlauf/Upload-Ergebnisse werden danach gelöscht |
| `DATA_DIR` | Temp-Ordner | Ablage für Verlauf, Upload-Ergebnisse und Protokoll (`logs/pdf2md.log`) |
| `NO_BROWSER` | – | Beliebiger Wert: Browser nicht automatisch öffnen |
| `VISION_URL` | `http://localhost:11434` | Basis-URL des Vision-Servers, bei OpenAI-kompatiblen Servern meist `…/v1` |
| `VISION_MODEL` | `qwen2.5vl:7b` | Modellname |
| `VISION_API_KEY` | – | API-Schlüssel, falls der Server einen verlangt |
| `VISION_API` | automatisch | `openai` oder `ollama`. Ohne Angabe: `openai`, wenn ein Schlüssel gesetzt ist oder die URL auf `/v1` endet |
| `VISION_NO_PROXY` | – | `on`: Vision-Server direkt ansprechen, ohne den Proxy aus Systemeinstellungen bzw. `HTTPS_PROXY` (in der Oberfläche: „Ohne Proxy verbinden“) |
| `VISION_TIMEOUT` | `180` | Sekunden pro Bild |
| `VISION_MAX_TOKENS` | – | Obergrenze der Antwortlänge (manche Gateways verlangen sie) |
| `VISION_PROMPT` | (deutscher Standardprompt) | Eigener Prompt für Bildbeschreibungen |
| `VISION_PAGE_PROMPT` | (deutscher Standardprompt) | Eigener Prompt, wenn das Modell ganze Seiten liest |
| `VISION_SETTINGS` | – | `on`: Modelle auch im Netzwerk-Betrieb in der Oberfläche ändern und testen |
| `CONFIG_DIR` | Einstellungsordner des Systems | Ablage der in der Oberfläche angelegten Modelle |

</details>

### Sicherheit

Der Ordner-Modus kann Dateien auf dem Rechner lesen und schreiben. Er ist deshalb nur aktiv, wenn
die App lokal läuft (`127.0.0.1`) oder `FOLDER_ROOTS` gesetzt ist. Damit fremde Webseiten im
Browser nicht auf die App zugreifen können, nimmt sie nur Anfragen an localhost, an IP-Adressen
oder an Namen aus `ALLOWED_HOSTS` an (Schutz vor DNS-Rebinding) und lehnt ändernde Anfragen ab,
die von einer anderen Webseite kommen. Wer die App über einen Namen aufruft
(z. B. `http://nas.local:8000`), trägt diesen in `ALLOWED_HOSTS` ein.

## API

<details>
<summary><b>Beispiele mit curl</b></summary>

```bash
# Upload
curl -F files=@dokument.pdf -F chunks=true http://localhost:8000/api/upload        # → {"job_id": …}
# Ordner
curl -F path=/daten/docs -F types=pdf,word http://localhost:8000/api/folder        # → {"job_id": …}
# Status / Ergebnis
curl http://localhost:8000/api/jobs/<job_id>
curl http://localhost:8000/api/jobs/<job_id>/items/0/markdown
# korrigiertes Markdown speichern
curl -X PUT --data-binary @korrigiert.md http://localhost:8000/api/jobs/<job_id>/items/0/markdown
# Fehlerbericht (ein Job bzw. alle Jobs im Verlauf)
curl -OJ http://localhost:8000/api/jobs/<job_id>/report
curl -OJ http://localhost:8000/api/report
```

</details>

## Mitmachen

Fehler und Ideen gern als [Issue](https://github.com/endofpen/pdf2md/issues) – am besten mit dem
Fehlerbericht aus der Oberfläche. Aufbau und Begriffe stehen in [GLOSSARY.md](GLOSSARY.md).

```bash
python tests/unit_test.py    # schnell, ohne echte Umwandlung: Jobs, Umwandlungsplan, Ergebnisdateien, Optionen
python tests/smoke_test.py   # wandelt die Beispieldateien in tests/ wirklich um
```

## Lizenz

[AGPL-3.0](LICENSE) – wie die verwendete Bibliothek [PyMuPDF](https://github.com/pymupdf/PyMuPDF).
