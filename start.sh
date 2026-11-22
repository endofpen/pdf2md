#!/usr/bin/env bash
# Startet PDF -> Markdown.
#  - Offline-Paket (mit Ordner python/): startet sofort, ohne Internet.
#  - Quellcode-Version: legt beim ersten Start eine virtuelle Umgebung an (Internet nötig).
set -e
cd "$(dirname "$0")"

if [ -x python/bin/python3 ]; then
  exec python/bin/python3 -m app
fi

# Python 3.10 oder neuer?
py_ok() {
  "$@" -c 'import sys; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1
}

# Eine vorhandene Umgebung mit zu altem Python (z. B. macOS-eigenes 3.9) neu anlegen.
if [ -d .venv ] && ! py_ok .venv/bin/python; then
  echo "Vorhandene Umgebung nutzt ein zu altes Python – wird neu angelegt ..."
  rm -rf .venv
fi

if [ ! -d .venv ]; then
  PY=""
  for c in python3.14 python3.13 python3.12 python3.11 python3.10 python3 python \
           /Library/Frameworks/Python.framework/Versions/Current/bin/python3 \
           /opt/homebrew/bin/python3 /usr/local/bin/python3; do
    if command -v "$c" >/dev/null 2>&1 && py_ok "$c"; then PY="$c"; break; fi
  done

  if [ -n "$PY" ]; then
    echo "Erster Start: richte Umgebung ein (dauert ca. 1-2 Minuten) ..."
    "$PY" -m venv .venv
  elif UV="$(command -v uv || ls "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv" 2>/dev/null | head -n1)" && [ -n "$UV" ]; then
    # uv lädt bei Bedarf selbst ein passendes Python herunter.
    echo "Erster Start: richte Umgebung ein (dauert ca. 1-2 Minuten) ..."
    "$UV" venv --seed --python 3.12 .venv
  else
    found="$(command -v python3 >/dev/null 2>&1 && python3 --version 2>&1 || echo "keins")"
    cat >&2 <<EOF
Python 3.10 oder neuer wird benötigt (gefunden: $found).

Möglichkeiten:
  - Python von https://www.python.org/downloads/ installieren
  - oder uv installieren (bringt sein eigenes Python mit):
      curl -LsSf https://astral.sh/uv/install.sh | sh
  - ohne Internet: Offline-Paket verwenden (siehe OFFLINE.md)
Danach ./start.sh erneut ausführen.
EOF
    exit 1
  fi
fi

. .venv/bin/activate
if [ ! -f .venv/.installed ] || [ requirements.txt -nt .venv/.installed ]; then
  python -m pip install -r requirements.txt -q --disable-pip-version-check
  touch .venv/.installed
fi

exec python -m app
