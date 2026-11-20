# PDF → Markdown

Lokale Web-App, die PDF-Dateien in sauberes **Markdown** umwandelt – ideal, um lokale LLMs
(Ollama, LM Studio, Open WebUI, AnythingLLM, GPT4All …) mit eigenen Dokumenten anzureichern.

![Screenshot](docs/screenshot.png)

## Was sie kann

- **Text, Überschriften, Listen, Tabellen** → Markdown (Layout-Erkennung via PyMuPDF4LLM)
- **Bilder & Grafiken** werden extrahiert – als Dateien (`images/`-Ordner im ZIP), Base64-eingebettet oder weggelassen
- **OCR** für gescannte Seiten und Text in Bildern (RapidOCR – keine Zusatzinstallation nötig)
- **Bildbeschreibungen per lokalem Vision-Modell** (optional): Ein Modell wie `qwen2.5vl` oder `llava`
  beschreibt jedes Bild als Text – so „sieht“ auch ein reines Text-LLM, was auf Diagrammen und Fotos ist
- Mehrere PDFs auf einmal, Vorschau, Kopieren, Download als `.md` oder `.zip`
- Läuft **komplett lokal und offline** – keine Daten verlassen deinen Rechner

## Starten

### Ohne Internet (Offline-Paket) – empfohlen

Unter **Releases** gibt es fertige Pakete für Windows, Linux und macOS, die ein portables
Python und alle Abhängigkeiten enthalten. Herunterladen, auf den Offline-Rechner kopieren,
entpacken, `start.bat` bzw. `./start.sh` starten – fertig. Kein Internet, keine Installation,
kein Python nötig. Details: **[OFFLINE.md](OFFLINE.md)**.

### Variante 1: Doppelklick (Python 3.10+ und Internet beim ersten Start erforderlich)

| System | Start |
|---|---|
| Windows | `start.bat` doppelklicken |
| macOS / Linux | `./start.sh` im Terminal |

Beim ersten Start wird automatisch eine virtuelle Umgebung eingerichtet (ca. 1–2 Minuten).
Danach öffnet sich der Browser auf <http://localhost:8000>.

### Variante 2: Docker

```bash
docker compose up -d
```

Dann <http://localhost:8000> öffnen. Ergebnisse werden zusätzlich im Ordner `./output` abgelegt –
diesen Ordner kannst du direkt in dein LLM-Tool einbinden.

### Variante 3: Kommandozeile (Stapelverarbeitung)

```bash
python -m app.cli meine_pdfs/ -o output/
```

Optionen: `--embed` (Bilder einbetten), `--no-images`, `--no-ocr`, `--page-separators`,
`--strip-header-footer`, `--describe-images`.

## Bildbeschreibung mit lokalem Vision-Modell

1. Ollama installieren und ein Vision-Modell laden:
   ```bash
   ollama pull qwen2.5vl:7b
   ```
2. In der Web-App „Bilder per lokalem Vision-Modell beschreiben“ anhaken.

Unter jedem Bild landet dann im Markdown ein Block:

```markdown
![Umsatzentwicklung 2020–2024](images/bericht.pdf-0003-01.png)

> **Bildbeschreibung:**
> Balkendiagramm: Umsatz stieg von 1,2 Mio. € (2020) auf 3,4 Mio. € (2024) …
```

Andere Server (LM Studio, llama.cpp, vLLM) über die OpenAI-kompatible API:

```bash
VISION_API=openai VISION_URL=http://localhost:1234/v1 VISION_MODEL=qwen2.5-vl-7b ./start.sh
```

## Konfiguration (Umgebungsvariablen)

| Variable | Standard | Bedeutung |
|---|---|---|
| `PORT` | `8000` | Port der Web-App |
| `HOST` | `127.0.0.1` | `0.0.0.0` für Zugriff aus dem Netzwerk |
| `OUTPUT_DIR` | – | Ergebnisse zusätzlich in diesen Ordner schreiben |
| `MAX_UPLOAD_MB` | `200` | Maximale Dateigröße |
| `JOB_TTL_MINUTES` | `120` | Temporäre Ergebnisse werden danach gelöscht |
| `NO_BROWSER` | – | Beliebiger Wert: Browser nicht automatisch öffnen |
| `VISION_API` | `ollama` | `ollama` oder `openai` |
| `VISION_URL` | `http://localhost:11434` | Adresse des Vision-Servers |
| `VISION_MODEL` | `qwen2.5vl:7b` | Modellname |
| `VISION_PROMPT` | (deutscher Standardprompt) | Eigener Prompt für Bildbeschreibungen |

## Tipps für LLM-Nutzung

- **Bilder als Dateien** ist der beste Standard: Das Markdown bleibt schlank, die Bilder liegen daneben.
  Base64-Einbettung bläht Dateien stark auf und ist für die meisten RAG-Tools ungeeignet.
- Text-LLMs können Bilder nicht lesen – für Diagramme, Screenshots oder Fotos die **Bildbeschreibung**
  aktivieren.
- **Kopf-/Fußzeilen entfernen** reduziert wiederholtes Rauschen (Seitenzahlen, Firmenname), kann aber
  bei ungewöhnlichen Layouts auch echten Inhalt erwischen – im Zweifel aus lassen.

## API

```bash
curl -F files=@dokument.pdf -F image_mode=files http://localhost:8000/api/convert
```

Antwort: JSON mit `job_id` und Markdown je Dokument. ZIP-Download: `GET /api/jobs/<job_id>/download`.

## Lizenz

AGPL-3.0 (wie die verwendete Bibliothek [PyMuPDF](https://github.com/pymupdf/PyMuPDF)).
