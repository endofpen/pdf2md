@echo off
REM Startet PDF -> Markdown.
REM  - Offline-Paket (mit Ordner python\): startet sofort, ohne Internet.
REM  - Quellcode-Version: legt beim ersten Start eine virtuelle Umgebung an (Internet noetig).
cd /d "%~dp0"
set PYTHONUTF8=1

if exist python\python.exe (
  python\python.exe -m app
  pause
  exit /b
)

where py >nul 2>nul && (set PY=py -3) || (set PY=python)
%PY% --version >nul 2>nul || (
  echo Python 3.10+ wird benoetigt: https://www.python.org/downloads/
  echo Ohne Internet: Offline-Paket verwenden, siehe OFFLINE.md
  pause
  exit /b 1
)

if not exist .venv (
  echo Erster Start: richte Umgebung ein ^(dauert ca. 1-2 Minuten^) ...
  %PY% -m venv .venv
)
call .venv\Scripts\activate.bat
if not exist .venv\.installed (
  python -m pip install -r requirements.txt -q --disable-pip-version-check || (pause & exit /b 1)
  echo ok> .venv\.installed
)

python -m app
pause
