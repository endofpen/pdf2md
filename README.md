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
- **Original daneben:** Bei PDFs steht in der Vorschau links die Original-Seite, rechts das Markdown.
  Beide Seiten laufen beim Scrollen mit, so fällt sofort auf, wo die Umwandlung danebenliegt.
- **Markdown bearbeiten:** Fehler direkt in der Vorschau korrigieren und speichern (auch neben dem
  Original). Download, ZIP und RAG-Abschnitte enthalten danach den korrigierten Stand.
- **Formate:** PDF, Word (`.docx`), PowerPoint (`.pptx`), Excel (`.xlsx`, `.xls`), HTML, E-Mail
  (`.eml` inkl. Anhängen, Outlook `.msg`)
- **Bilder & Grafiken** werden extrahiert – als Dateien (`bericht_images/`), Base64-eingebettet oder weggelassen
- **OCR** für gescannte Seiten und Text in Bildern (RapidOCR – keine Zusatzinstallation nötig)
- **Scans per Vision-Modell lesen** (optional): Das Modell liest gescannte Seiten (oder auf Wunsch
  jede Seite) samt Tabellen, Formeln und Handschrift; ist es nicht erreichbar, übernimmt die
  eingebaute Texterkennung
- **Mehrspaltige Seiten und Tabellen:** Eine Layout-Erkennung (PyMuPDF) liest Spalten in der
  richtigen Reihenfolge und erkennt Tabellen auch ohne Linien, auch auf gescannten Seiten
- **Metadaten-Kopf** (YAML): Titel, Autor, Datum, Quelle, Seitenzahl – damit das LLM Quellen nennen kann
- **Seitenmarkierungen** `<!-- Seite 12 -->` / `<!-- Folie 3 -->` – Antworten im Original nachprüfen
- **Abschnitte für RAG** (`bericht.chunks.jsonl`): an Überschriften geteilt, mit Überschriften-Pfad und Seiten
- **Tabellen** als Markdown oder HTML (besser bei komplexen Tabellen)
- **Bildbeschreibungen per Vision-Modell** (optional): lokal mit Ollama oder auf einem eigenen Server
  (vLLM, NVIDIA NIM, LiteLLM, Firmen-Gateway …) mit URL, Modellname und API-Schlüssel
- **Passwortgeschützte PDFs**: Passwort angeben oder nachträglich eingeben und erneut versuchen
- **Fortschritt pro Seite**, Abbrechen, **Verlauf** der letzten Umwandlungen (bleibt nach Neustart erhalten)
- **Fehlerbericht zum Weitergeben:** Bei Fehlern lädt „Fehlerbericht“ eine Markdown-Datei mit Umgebung,
  Paketversionen, Fehlermeldungen samt Traceback und Protokoll herunter – ohne Dokumentinhalte und
  Passwörter, der eigene Benutzerordner wird durch `~` ersetzt. Einfach an ein
  [GitHub-Issue](https://github.com/endofpen/pdf2md/issues/new) anhängen.
- **Hell, dunkel oder wie das System** – umschaltbar oben rechts

## Starten

### Ohne Internet (Offline-Paket) – empfohlen

Unter **Releases** gibt es zwei Varianten für Windows 10/11, beide mit portablem Python und allen
Abhängigkeiten, ohne Internet und ohne Administratorrechte:

- **`pdf2md-setup-windows-x64.exe`** ausführen: installiert pdf2md mit Eintrag im Startmenü (auf
  Wunsch auch auf dem Desktop) und lässt sich unter „Apps“ wieder entfernen.
- **`pdf2md-offline-windows-x64.zip`** entpacken und **`pdf2md.exe`** doppelklicken, z. B. vom USB-Stick.

pdf2md öffnet sich im Browser und legt ein Symbol in den Infobereich der Taskleiste: Klick darauf
öffnet pdf2md wieder, Rechtsklick → *Beenden* beendet es. Pakete für Linux, macOS und Docker lassen
sich mit `scripts/build_offline.py` selbst bauen.
Details: **[OFFLINE.md](OFFLINE.md)**.

### Aus dem Quellcode (Python 3.11+ und Internet beim ersten Start)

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
deinen Originalen. Ein Offline-Image baut `python scripts/build_offline.py --only-docker`.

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

## Vision-Modell: Bilder beschreiben und Scans lesen

Ein Vision-Modell kann zwei Dinge übernehmen, beide unter **Optionen**:

- **Bilder beschreiben** anhaken: Unter jedem Bild landet ein Block `> **Bildbeschreibung:** …`.
- **Texterkennung → Gelesen von:** *Vision-Modell, nur Scans* schickt gescannte Seiten als Bild ans
  Modell, das sie als Markdown abliest (Lesereihenfolge bei Spalten, Tabellen, Formeln als LaTeX,
  Handschrift). *Vision-Modell, alle Seiten* macht das für jede Seite, etwa bei sehr komplexen
  Tabellen. Normale Seiten mit echtem Text bleiben sonst beim schnellen, eingebauten Weg. Antwortet
  das Modell nicht, liest die eingebaute Texterkennung weiter und das Ergebnis nennt die Seite.
  Nur für PDFs; Bilder auf vom Modell gelesenen Seiten werden kurz als `[Abbildung: …]` beschrieben.

**Modell auf einem Server (Firma, Rechenzentrum, Cloud).** Fast alle Server sprechen die
OpenAI-kompatible API: vLLM, NVIDIA NIM, LiteLLM, Open WebUI, LM Studio, llama.cpp und die meisten
Firmen-Gateways. Gebraucht werden dieselben Angaben wie z. B. für OpenCode: Adresse (Basis-URL,
meist auf `/v1` endend), Modellname und ggf. API-Schlüssel.

Unter **Optionen → Modelle verwalten** lassen sich beliebig viele Modelle anlegen.
**Verbindung testen** schickt ein Testbild (roter Kreis) an das Modell und zeigt dessen Antwort. So
sieht man sofort, ob Adresse, Schlüssel und Modellname stimmen und ob das Modell überhaupt Bilder
lesen kann; ein reines Textmodell fällt dabei auf. Getestet werden die Eingaben auch vor dem Speichern.

- Gespeichert wird in `vision-models.json` im Einstellungsordner (Windows `%APPDATA%\pdf2md`,
  macOS `~/Library/Application Support/pdf2md`, Linux `~/.config/pdf2md`, änderbar mit `CONFIG_DIR`).
  Der Ordner liegt außerhalb des Programms, ein neues Offline-Paket übernimmt die Modelle also.
- Der API-Schlüssel wird als `Authorization: Bearer …` gesendet und nie wieder angezeigt, auch nicht
  im Protokoll oder Fehlerbericht. Wer die Adresse eines Modells ändert, muss den Schlüssel neu
  eingeben, damit er nie unbemerkt an einen anderen Server geht.
- Anlegen, ändern und testen geht nur, wenn pdf2md lokal läuft (`HOST=127.0.0.1`). Im
  Netzwerk-Betrieb sind die Modelle nur auswählbar; `VISION_SETTINGS=on` hebt das auf.
- Denk-Abschnitte von Reasoning-Modellen (`<think>…</think>`) werden aus der Antwort entfernt.
- Kommandozeile: `python -m app.cli bericht.pdf --describe-images --vision-model "Nemotron Firma"`,
  Scans per Modell lesen: `--ocr-engine vision` (oder `vision_all` für jede Seite).

Alternativ lässt sich ein Modell fest in **`pdf2md.env`** neben `start.bat`/`start.sh` eintragen
(Vorlage: [`pdf2md.env.example`](pdf2md.env.example)), etwa für Docker oder eine zentrale Vorgabe.
Es erscheint dann als erstes Modell in der Liste:

```ini
VISION_URL=https://llm.example.com/v1
VISION_MODEL=nemotron-vlm
VISION_API_KEY=dein-schluessel
```

**Lokal mit Ollama** (Standard, wenn nichts eingetragen ist): Ollama installieren, ein
Vision-Modell laden (`ollama pull qwen2.5vl:7b`), fertig.

Achtung: Mit einem Server-Modell verlassen die Bilder den Rechner. Für vertrauliche Dokumente
nur Server im eigenen Netz verwenden.

## Konfiguration

Alle Einstellungen gehen als Umgebungsvariable oder als Zeile `NAME=Wert` in der Datei
`pdf2md.env` neben `start.bat`/`start.sh`. Umgebungsvariablen haben Vorrang; eine andere Datei
lässt sich mit `PDF2MD_ENV=/pfad/zur/datei` angeben.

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
| `VISION_TIMEOUT` | `180` | Sekunden pro Bild |
| `VISION_MAX_TOKENS` | – | Obergrenze der Antwortlänge (manche Gateways verlangen sie) |
| `VISION_PROMPT` | (deutscher Standardprompt) | Eigener Prompt für Bildbeschreibungen |
| `VISION_PAGE_PROMPT` | (deutscher Standardprompt) | Eigener Prompt, wenn das Modell ganze Seiten liest |
| `VISION_SETTINGS` | – | `on`: Modelle auch im Netzwerk-Betrieb in der Oberfläche ändern und testen |
| `CONFIG_DIR` | Einstellungsordner des Systems | Ablage der in der Oberfläche angelegten Modelle |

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
# korrigiertes Markdown speichern
curl -X PUT --data-binary @korrigiert.md http://localhost:8000/api/jobs/<job_id>/items/0/markdown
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
