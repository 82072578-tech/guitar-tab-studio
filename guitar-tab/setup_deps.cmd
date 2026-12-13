@echo off
setlocal EnableExtensions
rem GuitarTab Studio - optional dependency setup (portable).
rem Usage: setup_deps.cmd
rem   Creates .venv if missing, installs requirements.txt, reports ffmpeg status.

set "GT_ROOT=%~dp0"
if "%GT_ROOT:~-1%"=="\" set "GT_ROOT=%GT_ROOT:~0,-1%"
cd /d "%GT_ROOT%"
set "PYTHONUTF8=1"

set "GT_BASE="
call :try_file "%GUITARTAB_PYTHON%"
call :try_file "%GT_PYTHON%"
rem Prefer the DSH runtime when present: it ships numpy, so the new .venv can
rem reuse it via --system-site-packages and usually needs no network.
if not defined GT_BASE call :try_dsh
if not defined GT_BASE call :try_py_launcher
if not defined GT_BASE call :try_python
if not defined GT_BASE (
  echo [GuitarTab] Python 3 was not found.
  echo [GuitarTab] Install Python 3.10+ from python.org, or set GUITARTAB_PYTHON
  echo [GuitarTab] to python.exe, then run this script again.
  exit /b 1
)
echo [GuitarTab] Base Python: %GT_BASE%

if not exist ".venv\Scripts\python.exe" (
  echo [GuitarTab] Creating project virtual environment .venv ...
  %GT_BASE% -m venv --system-site-packages ".venv"
  if errorlevel 1 (
    echo [GuitarTab] Failed to create .venv.
    exit /b 1
  )
)
set "GT_VENV_PY=%GT_ROOT%\.venv\Scripts\python.exe"

"%GT_VENV_PY%" -c "import numpy" >nul 2>nul
if errorlevel 1 (
  echo [GuitarTab] Installing dependencies from requirements.txt ...
  "%GT_VENV_PY%" -m pip install --upgrade pip
  "%GT_VENV_PY%" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo [GuitarTab] Dependency installation failed. Check your network/proxy and retry.
    exit /b 1
  )
)

rem Offline consistency check with pinned requirements.
set "PIP_NO_INDEX=1"
"%GT_VENV_PY%" -m pip install --no-index --disable-pip-version-check -q -r requirements.txt >nul 2>nul
set "PIP_NO_INDEX="
if errorlevel 1 echo [GuitarTab] Warning: requirements are not fully satisfied offline.

"%GT_VENV_PY%" -c "import numpy, backend, tests; print('[GuitarTab] Python env ok')"

rem ffmpeg discovery goes through backend (portable; no hardcoded user paths).
"%GT_VENV_PY%" -c "from backend.audio_io import ffmpeg_path; p=ffmpeg_path(); print('[GuitarTab] ffmpeg:', p or 'NOT FOUND'); raise SystemExit(0 if p else 2)"
if errorlevel 1 (
  echo [GuitarTab] ffmpeg was not found. Install one of:
  echo   winget install Gyan.FFmpeg
  echo   choco install ffmpeg
  echo   scoop install ffmpeg
  echo   or set GUITARTAB_FFMPEG to ffmpeg.exe
  echo [GuitarTab] Without ffmpeg, WAV analysis still works; other formats need it.
)

echo [GuitarTab] Dependency setup finished.
exit /b 0

:try_file
if defined GT_BASE exit /b 0
if "%~1"=="" exit /b 0
if exist "%~1" set GT_BASE="%~1"
exit /b 0

:try_py_launcher
rem Use py.exe (not "py"): in this folder a bare "py" would resolve to py.cmd
rem itself and recurse while the project launcher is being probed.
where py.exe >nul 2>nul
if errorlevel 1 exit /b 0
py.exe -3 -c "import sys" >nul 2>nul
if errorlevel 1 exit /b 0
set "GT_BASE=py.exe -3"
exit /b 0

:try_python
where python.exe >nul 2>nul
if errorlevel 1 exit /b 0
set "GT_BASE=python.exe"
exit /b 0

:try_dsh
for /d %%D in ("%USERPROFILE%\.dsh\dsh-runtimes\*") do (
  if not defined GT_BASE if exist "%%~D\dependencies\python\python.exe" (
    "%%~D\dependencies\python\python.exe" -c "import numpy" >nul 2>nul
    if not errorlevel 1 set GT_BASE="%%~D\dependencies\python\python.exe"
  )
)
exit /b 0
