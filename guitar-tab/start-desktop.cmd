@echo off
rem ===========================================================================
rem GuitarTab Studio desktop (Tkinter) launcher — no console window.
rem   pythonw + same interpreter policy as py.cmd (project .venv, bundled fallback)
rem Usage: guitar-tab\start-desktop.cmd [audio file]
rem ===========================================================================
setlocal
for %%I in ("%~dp0.") do set "GT_ROOT=%%~fI"
cd /d "%GT_ROOT%"
if defined PYTHONPATH (
  set "PYTHONPATH=%GT_ROOT%;%PYTHONPATH%"
) else (
  set "PYTHONPATH=%GT_ROOT%"
)
set "PYTHONUTF8=1"

set "GT_PYW=%GT_ROOT%\.venv\Scripts\pythonw.exe"
if exist "%GT_PYW%" (
  "%GT_PYW%" -c "import numpy" >nul 2>nul
  if errorlevel 1 set "GT_PYW="
)
if not defined GT_PYW set "GT_PYW=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\pythonw.exe"
if not exist "%GT_PYW%" set "GT_PYW=C:\Users\82072\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\pythonw.exe"
if not exist "%GT_PYW%" (
  echo [GuitarTab] ERROR: no pythonw interpreter found. Run guitar-tab\setup_deps.cmd first. 1>&2
  pause
  exit /b 9009
)

start "" "%GT_PYW%" "%GT_ROOT%\desktop.py" %*
exit /b 0
