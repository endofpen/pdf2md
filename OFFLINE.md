# Betrieb ohne Internet

PDF → Markdown braucht **im Betrieb kein Internet**: Weboberfläche, Layout-Erkennung,
OCR-Modelle und JavaScript-Bibliotheken liegen vollständig lokal vor. Nur die **Installation**
braucht normalerweise Internet – dafür gibt es fertige Offline-Pakete.

## Variante A: Offline-Paket (empfohlen)

Enthält ein portables Python und alle Abhängigkeiten. Auf dem Zielrechner muss **nichts**
installiert sein – auch kein Python.

1. Auf einem Rechner **mit** Internet das passende Paket herunterladen:
   **GitHub → Releases** (rechte Seite der Repo-Startseite)

   | Datei | System |
   |---|---|
   | `pdf2md-offline-windows-x64.zip` | Windows 10/11, 64 Bit |
   | `pdf2md-offline-linux-x64.tar.gz` | Linux x86_64 |
   | `pdf2md-offline-linux-arm64.tar.gz` | Linux ARM64 (z.B. Raspberry Pi 5, Server) |
   | `pdf2md-offline-macos-arm64.tar.gz` | macOS mit Apple Silicon |

2. Datei auf den Offline-Rechner kopieren (USB-Stick, Netzlaufwerk …).
3. Entpacken und starten:
   - **Windows:** ZIP entpacken (Rechtsklick → *Alle extrahieren*), dann `pdf2md\start.bat` doppelklicken.
     Falls Windows SmartScreen warnt: *Weitere Informationen → Trotzdem ausführen*.
   - **Linux/macOS:**
     ```bash
     tar xzf pdf2md-offline-linux-x64.tar.gz
     ./pdf2md/start.sh
     ```
     macOS: Falls Gatekeeper blockiert, einmalig `xattr -dr com.apple.quarantine pdf2md` ausführen.
4. Browser öffnet sich auf <http://localhost:8000>.

Funktionstest auf dem Offline-Rechner (optional):

```bash
pdf2md/python/bin/python3 pdf2md/tests/smoke_test.py     # Linux/macOS
pdf2md\python\python.exe pdf2md\tests\smoke_test.py       # Windows
```

## Variante B: Docker-Image

Passend zur Architektur des Offline-Rechners aus den Releases laden:

| Datei | Für |
|---|---|
| `pdf2md-docker-image-amd64.tar.gz` | Intel/AMD (die meisten PCs und Server) |
| `pdf2md-docker-image-arm64.tar.gz` | Apple Silicon (M1–M4), ARM-Server, Raspberry Pi |

Auf dem Offline-Rechner:

```bash
docker load -i pdf2md-docker-image-arm64.tar.gz
docker run -d -p 8000:8000 --name pdf2md \
  -e FOLDER_ROOTS=/dokumente -v ~/Dokumente:/dokumente \
  pdf2md:latest
```

`~/Dokumente` durch den Ordner ersetzen, dessen Dateien umgewandelt werden sollen – die
Markdown-Dateien landen direkt neben den Originalen. Alternativ mit dem `docker-compose.yml`
aus dem Repo: `docker compose up -d --no-build`.

## Pakete selbst bauen

Auf einem Rechner mit Internet und Python 3.10+ (Windows, Linux oder macOS – die Pakete für
alle Zielsysteme lassen sich von jedem System aus bauen):

```bash
python scripts/build_offline.py                 # alle Plattformen
python scripts/build_offline.py windows-x64     # nur eine Plattform
python scripts/build_offline.py --docker        # zusätzlich Docker-Image (Docker nötig, Architektur des Build-Rechners)
```

Ergebnis liegt in `dist/`.

## Bildbeschreibung offline

Die optionale Bildbeschreibung nutzt ein lokales Vision-Modell (Ollama, LM Studio …), das
ebenfalls offline läuft. Das Modell muss vorher einmal auf den Offline-Rechner gebracht werden,
z.B. bei Ollama durch Kopieren des Modellordners (`~/.ollama/models` bzw.
`%USERPROFILE%\.ollama\models`) von einem Rechner, auf dem `ollama pull qwen2.5vl:7b` lief.
