# Begriffe

Die Wörter, mit denen Code, Oberfläche und Gespräche über pdf2md dieselben Dinge meinen.

**Job**: Ein Auftrag aus der Oberfläche oder API, also ein Upload oder ein Ordner. Er besteht aus
Einträgen, läuft im Hintergrund und steht danach im Verlauf. Zustände: `queued`, `running`, `done`,
`cancelled`, `error`. Nur `app/jobs.py` ändert Zustände; alle anderen Module lesen Sichten
(`view`, `summary`, `report_data`) oder die Ergebnisdateien fertiger Einträge (`outputs`).

**Eintrag**: Eine Datei in einem Job. Zustände: `pending`, `running`, `done`, `error`, `cancelled`,
`skipped`. Wiederholen lassen sich nur `error` und `cancelled`. `skipped` bleibt immer übersprungen,
damit eine fremde .md-Datei nie überschrieben wird.

**Umwandlungsplan** (`app/plan.py`): Legt für jede Quelldatei das Ziel (`.md`) fest, ihren Zustand
(`new`, `current`, `outdated`, `foreign`) und ob sie übersprungen wird. Ordner-Modus, Ordner-Browser,
Upload und Kommandozeile nutzen denselben Plan.

**Fremde .md-Datei** (`foreign`): Eine .md-Datei am Zielort, die nicht von pdf2md stammt (ohne
`converter: pdf2md`). Sie wird nie überschrieben.

**Ergebnisdateien** (`app/outputs.py`, `Outputs`): Was eine Umwandlung erzeugt, nämlich `bericht.md`,
`bericht_images/` und `bericht.chunks.jsonl`. Dort ist festgelegt, wie diese Dateien heißen, wie
Bilder verlinkt werden, woran pdf2md eigene Dateien erkennt und welche Bilder ausgeliefert werden.

**Bildordner**: `<name>_images/` neben einer von pdf2md erzeugten `<name>.md`. Ein Ordner des
Benutzers, der nur zufällig auf `_images` endet, ist keiner und wird ganz normal durchsucht.

**Optionen** (`app/options.py`): Einstellungen einer Umwandlung mit Standardwert und Prüfung an einer
Stelle. Das Passwort ist geheim und erscheint nie in Verlauf, Oberfläche oder Fehlerbericht.

**Modell** (für die Bildbeschreibung, `app/vision.py`): Eine Zugangs-Konfiguration aus Name, Adresse,
Modellname, API-Schlüssel und Schnittstelle (`openai` oder `ollama`). Modelle legt man in der
Oberfläche an oder trägt eines in `pdf2md.env` ein. Jede Umwandlung merkt sich in der Option
`vision_model`, welches Modell sie nutzt.

**Verbindungstest**: Schickt ein Testbild (roter Kreis) an ein Modell und prüft, ob die Antwort die
Farbe nennt. So zeigt er Verbindungsfehler und auch reine Textmodelle, die keine Bilder lesen.

**Fehlerbericht**: Markdown mit Umgebung, Optionen, Fehlermeldungen und Tracebacks zum Anhängen an
ein Issue. Er enthält keine Dokumentinhalte und keine Passwörter.

**Seitenleser** (Option `ocr_engine`): Wer gescannte Seiten liest. `builtin` ist die eingebaute
Texterkennung (offline), `vision` schickt nur gescannte Seiten ans Modell, `vision_all` jede Seite.
Gescannt heißt: Die Seite braucht Texterkennung und hat kaum echten Text oder ist größtenteils ein Bild.

**Original** (`Job.original`): Das Original-PDF eines fertigen Eintrags, aus dem die Vorschau die
Seiten links neben dem Markdown zeigt. Hochgeladene PDFs bleiben dafür bis zum Ablauf des Jobs liegen.

**Von Hand bearbeitet** (`edited`): Ein fertiger Eintrag, dessen Markdown in der Vorschau geändert
und gespeichert wurde. Erneutes Umwandeln überschreibt diese Änderungen.
