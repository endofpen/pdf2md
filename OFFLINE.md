# Betrieb ohne Internet

PDF → Markdown braucht **im Betrieb kein Internet**: Weboberfläche, Layout-Erkennung,
OCR-Modelle und JavaScript-Bibliotheken liegen vollständig lokal vor. Nur die **Installation**
braucht normalerweise Internet – dafür gibt es fertige Offline-Pakete.

## Variante A: Offline-Paket (empfohlen)

Enthält ein portables Python und alle Abhängigkeiten. Auf dem Zielrechner muss **nichts**
installiert sein – auch kein Python.

1. Auf einem Rechner **mit** Internet herunterladen: **GitHub → Releases** (rechte Seite der
   Repo-Startseite), für Windows 10/11 (64 Bit) eine der beiden Dateien:
   - `pdf2md-setup-windows-x64.exe`: Installationsprogramm (empfohlen)
   - `pdf2md-offline-windows-x64.zip`: dasselbe ohne Installation, etwa für einen USB-Stick

   Pakete für Linux und macOS lassen sich selbst bauen (siehe unten).

2. Datei auf den Offline-Rechner kopieren (USB-Stick, Netzlaufwerk …).
3. Installieren bzw. entpacken und starten:
   - **Windows, Installationsprogramm:** `pdf2md-setup-windows-x64.exe` ausführen. Installiert wird
     ohne Administratorrechte nach `%LOCALAPPDATA%\Programs\pdf2md`, mit Eintrag im Startmenü (auf
     Wunsch auch auf dem Desktop). Entfernen über *Einstellungen → Apps*.
   - **Windows, ZIP:** entpacken (Rechtsklick → *Alle extrahieren*), dann `pdf2md\pdf2md.exe`
     doppelklicken. `start.bat` startet pdf2md stattdessen mit Konsolenfenster (zeigt Meldungen).
   - Beide Varianten sind nicht signiert. Warnt Windows SmartScreen: *Weitere Informationen →
     Trotzdem ausführen*.
   - pdf2md öffnet den Browser und legt ein Symbol in den Infobereich der Taskleiste. Klick darauf
     öffnet pdf2md wieder, Rechtsklick → *Beenden* beendet es.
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

Auf einem Rechner mit Internet und Docker selbst bauen (siehe unten,
`python scripts/build_offline.py --only-docker`). Das Image passt zur Architektur dieses Rechners:
`pdf2md-docker-image-amd64.tar.gz` für Intel/AMD, `pdf2md-docker-image-arm64.tar.gz` für
Apple Silicon und ARM-Server.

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
python scripts/build_offline.py windows-x64 --installer   # dazu pdf2md-setup (nur unter Windows, Inno Setup 6)
python scripts/build_offline.py --docker        # zusätzlich Docker-Image (Docker nötig, Architektur des Build-Rechners)
```

Ergebnis liegt in `dist/`.

## Bildbeschreibung offline

Die optionale Bildbeschreibung nutzt ein Vision-Modell im eigenen Netz, z. B. einen Firmen-Server
(URL, Modellname und API-Schlüssel in `pdf2md.env` eintragen, siehe README) oder ein lokales
Ollama, das ebenfalls offline läuft. Das Modell muss vorher einmal auf den Offline-Rechner gebracht werden,
z.B. bei Ollama durch Kopieren des Modellordners (`~/.ollama/models` bzw.
`%USERPROFILE%\.ollama\models`) von einem Rechner, auf dem `ollama pull qwen2.5vl:7b` lief.
