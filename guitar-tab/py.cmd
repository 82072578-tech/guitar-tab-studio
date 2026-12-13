@echo off
setlocal EnableExtensions
rem GuitarTab Studio - portable Python launcher for Windows.

rem Discovery order (overridable): GUITARTAB_PYTHON, GT_PYTHON, .venv,
rem py.exe -3, python.exe, DSH runtime. The chosen interpreter must import numpy.
rem Always use .exe names: a bare "py" in this folder resolves to py.cmd itself
rem (current-directory search), which would recurse when probing the launcher.

set "GT_ROOT=%~dp0"
if "%GT_ROOT:~-1%"=="\" set "GT_ROOT=%GT_ROOT:~0,-1%"
set "PYTHONPATH=%GT_ROOT%"
set "PYTHONUTF8=1"

set "GT_PY_CMD="
call :try_file "%GUITARTAB_PYTHON%"
call :try_file "%GT_PYTHON%"
if not defined GT_PY_CMD call :try_venv
rem DSH runtime is known to carry numpy; prefer it over a bare launcher that
rem may point at a Python without numpy (e.g. Windows Apps alias or 3.15).
if not defined GT_PY_CMD call :try_dsh
if not defined GT_PY_CMD call :try_py_launcher
if not defined GT_PY_CMD call :try_python

if not defined GT_PY_CMD (
  echo [GuitarTab] Python 3 was not found.
  echo [GuitarTab] Install Python 3.10+ with numpy, set GUITARTAB_PYTHON to python.exe,
  echo [GuitarTab] or run setup_deps.cmd in this folder once.
  exit /b 9009
)

%GT_PY_CMD% -c "import numpy" >nul 2>nul
if errorlevel 1 (
  echo [GuitarTab] Python found but numpy is missing: %GT_PY_CMD%
  echo [GuitarTab] Set GUITARTAB_PYTHON to a Python with numpy, or run setup_deps.cmd.
  exit /b 9009
)

if /i "%GUITARTAB_VERBOSE%"=="1" echo [GuitarTab] Python: %GT_PY_CMD%
%GT_PY_CMD% %*
exit /b %ERRORLEVEL%

:try_file
if defined GT_PY_CMD exit /b 0
if "%~1"=="" exit /b 0
if exist "%~1" set GT_PY_CMD="%~1"
exit /b 0

:try_venv
set "GT_VENV=%GT_ROOT%\.venv\Scripts\python.exe"
if not exist "%GT_VENV%" exit /b 0
"%GT_VENV%" -c "import numpy" >nul 2>nul
if not errorlevel 1 set GT_PY_CMD="%GT_VENV%"
exit /b 0

:try_py_launcher
where py.exe >nul 2>nul
if errorlevel 1 exit /b 0
py.exe -3 -c "import sys" >nul 2>nul
if errorlevel 1 exit /b 0
set "GT_PY_CMD=py.exe -3"
exit /b 0

:try_python
where python.exe >nul 2>nul
if errorlevel 1 exit /b 0
set "GT_PY_CMD=python.exe"
exit /b 0

:try_dsh
for /d %%D in ("%USERPROFILE%\.dsh\dsh-runtimes\*") do (
  if not defined GT_PY_CMD if exist "%%~D\dependencies\python\python.exe" (
    "%%~D\dependencies\python\python.exe" -c "import numpy" >nul 2>nul
    if not errorlevel 1 set GT_PY_CMD="%%~D\dependencies\python\python.exe"
  )
)
exit /b 0
