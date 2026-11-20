#!/usr/bin/env bash
# Startet PDF -> Markdown.
#  - Offline-Paket (mit Ordner python/): startet sofort, ohne Internet.
#  - Quellcode-Version: legt beim ersten Start eine virtuelle Umgebung an (Internet nötig).
set -e
cd "$(dirname "$0")"

if [ -x python/bin/python3 ]; then
  exec python/bin/python3 -m app
fi

PY=python3
command -v $PY >/dev/null 2>&1 || PY=python
if ! command -v $PY >/dev/null 2>&1; then
  echo "Python 3.10+ wird benötigt: https://www.python.org/downloads/" >&2
  echo "Ohne Internet: Offline-Paket verwenden (siehe OFFLINE.md)." >&2
  exit 1
fi

if [ ! -d .venv ]; then
  echo "Erster Start: richte Umgebung ein (dauert ca. 1-2 Minuten) ..."
  $PY -m venv .venv
fi
. .venv/bin/activate
if [ ! -f .venv/.installed ] || [ requirements.txt -nt .venv/.installed ]; then
  pip install -r requirements.txt -q --disable-pip-version-check
  touch .venv/.installed
fi

exec python -m app
