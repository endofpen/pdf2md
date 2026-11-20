#!/usr/bin/env bash
# Startet PDF -> Markdown. Beim ersten Start wird eine virtuelle Umgebung angelegt.
set -e
cd "$(dirname "$0")"

PY=python3
command -v $PY >/dev/null 2>&1 || PY=python
if ! command -v $PY >/dev/null 2>&1; then
  echo "Python 3.10+ wird benötigt: https://www.python.org/downloads/" >&2
  exit 1
fi

if [ ! -d .venv ]; then
  echo "Erster Start: richte Umgebung ein (dauert ca. 1 Minute) ..."
  $PY -m venv .venv
fi
. .venv/bin/activate
if [ ! -f .venv/.installed ] || [ requirements.txt -nt .venv/.installed ]; then
  pip install --upgrade pip -q
  pip install -r requirements.txt -q
  touch .venv/.installed
fi

exec python -m app
