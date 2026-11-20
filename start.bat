@echo off
REM Startet PDF -> Markdown. Beim ersten Start wird eine virtuelle Umgebung angelegt.
cd /d "%~dp0"

where py >nul 2>nul && (set PY=py -3) || (set PY=python)
%PY% --version >nul 2>nul || (
  echo Python 3.10+ wird benoetigt: https://www.python.org/downloads/
  pause
  exit /b 1
)

if not exist .venv (
  echo Erster Start: richte Umgebung ein ^(dauert ca. 1 Minute^) ...
  %PY% -m venv .venv
)
call .venv\Scripts\activate.bat
if not exist .venv\.installed (
  python -m pip install --upgrade pip -q
  python -m pip install -r requirements.txt -q || (pause & exit /b 1)
  echo ok> .venv\.installed
)

python -m app
pause
