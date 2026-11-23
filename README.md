# PDF → Markdown

Lokale Web-App, die **PDF, Word, PowerPoint, Excel, HTML und E-Mails** in sauberes **Markdown**
umwandelt – ideal, um lokale LLMs (Ollama, LM Studio, Open WebUI, AnythingLLM, GPT4All …) mit
eigenen Dokumenten anzureichern. Läuft **komplett offline**.

![Screenshot](docs/screenshot.png)

## Was sie kann

- **Ganze Ordner umwandeln** – inkl. Unterordnern; das Markdown landet **neben der Originaldatei**
  (`bericht.pdf` → `bericht.md`). Pfad eintippen oder per Ordner-Browser wählen, Dateitypen auswählen.
  Bereits umgewandelte Dateien werden übersprungen, eigene `.md`-Dateien nie überschrieben.
- **Dateien hochladen** – mehrere auf einmal, Vorschau, Download als `.md` oder `.zip`
- **Formate:** PDF, Word (`.docx`), PowerPoint (`.pptx`), Excel (`.xlsx`, `.xls`), HTML, E-Mail
  (`.eml` inkl. Anhängen, Outlook `.msg`)
- **Bilder & Grafiken** werden extrahiert – als Dateien (`bericht_images/`), Base64-eingebettet oder weggelassen
- **OCR** für gescannte Seiten und Text in Bildern (RapidOCR – keine Zusatzinstallation nötig)
- **Metadaten-Kopf** (YAML): Titel, Autor, Datum, Quelle, Seitenzahl – damit das LLM Quellen nennen kann
- **Seitenmarkierungen** `<!-- Seite 12 -->` / `<!-- Folie 3 -->` – Antworten im Original nachprüfen
- **Abschnitte für RAG** (`bericht.chunks.jsonl`): an Überschriften geteilt, mit Überschriften-Pfad und Seiten
- **Tabellen** als Markdown oder HTML (besser bei komplexen Tabellen)
- **Bildbeschreibungen per lokalem Vision-Modell** (optional): z.B. `qwen2.5vl` beschreibt jedes Bild als Text
- **Passwortgeschützte PDFs**: Passwort angeben oder nachträglich eingeben und erneut versuchen
- **Fortschritt pro Seite**, Abbrechen, **Verlauf** der letzten Umwandlungen (bleibt nach Neustart erhalten)
- **Fehlerbericht zum Weitergeben:** Bei Fehlern lädt „Fehlerbericht“ eine Markdown-Datei mit Umgebung,
  Paketversionen, Fehlermeldungen samt Traceback und Protokoll herunter – ohne Dokumentinhalte und
  Passwörter, der eigene Benutzerordner wird durch `~` ersetzt. Einfach an ein
  [GitHub-Issue](https://github.com/endofpen/pdf2md/issues/new) anhängen.
- **Hell, dunkel oder wie das System** – umschaltbar oben rechts

## Starten

### Ohne Internet (Offline-Paket) – empfohlen

Unter **Releases** gibt es fertige Pakete für Windows, Linux und macOS mit portablem Python und
allen Abhängigkeiten. Herunterladen, auf den Offline-Rechner kopieren, entpacken,
`start.bat` bzw. `./start.sh` starten – kein Internet, keine Installation, kein Python nötig.
Details: **[OFFLINE.md](OFFLINE.md)**.

### Aus dem Quellcode (Python 3.10+ und Internet beim ersten Start)

| System | Start |
|---|---|
| Windows | `start.bat` doppelklicken |
| macOS / Linux | `./start.sh` im Terminal |

Der Browser öffnet sich auf <http://localhost:8000>.

### Docker

In `docker-compose.yml` den Ordner mit deinen Dokumenten eintragen (Standard: `./dokumente`), dann:

```bash
docker compose up -d
```

Im Ordner-Modus der Oberfläche `/dokumente` wählen – die Markdown-Dateien erscheinen direkt neben
deinen Originalen. Offline-Images für Intel/AMD **und** Apple Silicon/ARM gibt es unter Releases.

### Kommandozeile

```bash
# ganzen Ordner umwandeln, Markdown neben die Originale (nur neue/geänderte Dateien)
python -m app.cli ~/Dokumente --types pdf,word,powerpoint --chunks

# alle Formate, alles neu
python -m app.cli /daten/handbuecher --types all --force

# einzelne Dateien in einen Ausgabeordner
python -m app.cli bericht.pdf folien.pptx -o ausgabe/
```

Im Offline-Paket statt `python` das mitgelieferte nutzen: `python/bin/python3 -m app.cli …`
(Windows: `python\python.exe -m app.cli …`). Alle Optionen: `--help`.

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

## Bildbeschreibung mit lokalem Vision-Modell

1. Ollama installieren und ein Vision-Modell laden: `ollama pull qwen2.5vl:7b`
2. In der Web-App „Bilder per lokalem Vision-Modell beschreiben“ anhaken.

Unter jedem Bild landet dann ein Block `> **Bildbeschreibung:** …`. Andere Server (LM Studio,
llama.cpp, vLLM) über die OpenAI-kompatible API:

```bash
VISION_API=openai VISION_URL=http://localhost:1234/v1 VISION_MODEL=qwen2.5-vl-7b ./start.sh
```

## Konfiguration (Umgebungsvariablen)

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
| `VISION_API` | `ollama` | `ollama` oder `openai` |
| `VISION_URL` | `http://localhost:11434` | Adresse des Vision-Servers |
| `VISION_MODEL` | `qwen2.5vl:7b` | Modellname |
| `VISION_PROMPT` | (deutscher Standardprompt) | Eigener Prompt für Bildbeschreibungen |

**Sicherheit:** Der Ordner-Modus kann Dateien auf dem Rechner lesen und schreiben. Er ist deshalb
nur aktiv, wenn die App lokal läuft (`127.0.0.1`) oder `FOLDER_ROOTS` gesetzt ist. Damit fremde
Webseiten im Browser nicht auf die App zugreifen können, nimmt sie nur Anfragen an localhost, an
IP-Adressen oder an Namen aus `ALLOWED_HOSTS` an (Schutz vor DNS-Rebinding) und lehnt ändernde
Anfragen ab, die von einer anderen Webseite kommen. Wer die App über einen Namen aufruft
(z. B. `http://nas.local:8000`), trägt diesen in `ALLOWED_HOSTS` ein.

## Tipps für LLM-Nutzung

- **Bilder als Dateien** ist der beste Standard; Base64-Einbettung bläht Dateien stark auf.
- Text-LLMs können Bilder nicht lesen – für Diagramme und Fotos die **Bildbeschreibung** aktivieren.
- **Abschnitte (JSONL)** sind für eigene RAG-Pipelines gedacht; Tools wie Open WebUI oder
  AnythingLLM lesen die `.md`-Dateien direkt und teilen selbst.
- **Kopf-/Fußzeilen entfernen** reduziert Rauschen, kann bei ungewöhnlichen Layouts aber echten Inhalt erwischen.

## API

```bash
# Upload
curl -F files=@dokument.pdf -F chunks=true http://localhost:8000/api/upload        # → {"job_id": …}
# Ordner
curl -F path=/daten/docs -F types=pdf,word http://localhost:8000/api/folder        # → {"job_id": …}
# Status / Ergebnis
curl http://localhost:8000/api/jobs/<job_id>
curl http://localhost:8000/api/jobs/<job_id>/items/0/markdown
# Fehlerbericht (ein Job bzw. alle Jobs im Verlauf)
curl -OJ http://localhost:8000/api/jobs/<job_id>/report
curl -OJ http://localhost:8000/api/report
```

## Entwicklung

Aufbau und Begriffe stehen in [GLOSSARY.md](GLOSSARY.md). Tests:

```bash
python tests/unit_test.py    # schnell, ohne echte Umwandlung: Jobs, Umwandlungsplan, Ergebnisdateien, Optionen
python tests/smoke_test.py   # wandelt die Beispieldateien in tests/ wirklich um
```

## Lizenz

AGPL-3.0 (wie die verwendete Bibliothek [PyMuPDF](https://github.com/pymupdf/PyMuPDF)).
