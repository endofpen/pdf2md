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

if exist .venv\Scripts\python.exe goto run

REM Python 3.11+ suchen. Der Python-Installer traegt sich oft nicht in PATH ein, und
REM WindowsApps\python.exe ist nur ein Platzhalter des Microsoft Store: deshalb jede Fundstelle pruefen.
set "PY="
for %%P in (py.exe) do if not "%%~$PATH:P"=="" call :try "%%~$PATH:P" -3
if not defined PY call :try "%LOCALAPPDATA%\Programs\Python\Launcher\py.exe" -3
if not defined PY call :try "%SystemRoot%\py.exe" -3
if not defined PY for %%P in (python.exe) do if not "%%~$PATH:P"=="" call :try "%%~$PATH:P"
for %%B in ("%LOCALAPPDATA%\Programs\Python" "%ProgramFiles%") do (
  if not defined PY for /f "delims=" %%D in ('dir /b /ad /o-n "%%~B\Python3*" 2^>nul') do (
    if not defined PY call :try "%%~B\%%D\python.exe"
  )
)

if not defined PY (
  echo Python 3.11 oder neuer wird benoetigt: https://www.python.org/downloads/
  echo Ohne Internet: Offline-Paket verwenden, siehe OFFLINE.md
  pause
  exit /b 1
)

echo Erster Start: richte Umgebung ein ^(dauert ca. 1-2 Minuten^) ...
%PY% -m venv .venv || (pause & exit /b 1)

:run
call .venv\Scripts\activate.bat
if not exist .venv\.installed (
  python -m pip install -r requirements.txt -q --disable-pip-version-check || (pause & exit /b 1)
  echo ok> .venv\.installed
)

python -m app
pause
exit /b

REM :try <python.exe oder py.exe> [-3] -- setzt PY, wenn es ein echtes Python 3.11+ ist
:try
if not exist "%~1" exit /b
"%~1" %2 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set PY="%~1" %2
exit /b
