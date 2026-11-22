import sys

__version__ = "2.0.0"

# Windows-Konsolen (cp1252/cp850) können nicht jedes Zeichen darstellen -> nie daran abstürzen
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass
