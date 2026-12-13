@echo off
rem ===========================================================================
rem GuitarTab Studio unified Python entry point (contract: SPEC.md section 3)
rem   1) Prefer project virtualenv guitar-tab\.venv (created by setup_deps.cmd)
rem   2) If .venv is missing or has no numpy, fall back to the bundled Python
rem      runtime (ships numpy, see docs/ENV.md)
rem   3) Always set PYTHONPATH=<guitar-tab> and PYTHONUTF8=1
rem Usage:
rem   guitar-tab\py.cmd -c "import backend, tests; print('skeleton-ok')"
rem   guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab
rem ===========================================================================
setlocal
for %%I in ("%~dp0.") do set "GT_ROOT=%%~fI"

if defined PYTHONPATH (
  set "PYTHONPATH=%GT_ROOT%;%PYTHONPATH%"
) else (
  set "PYTHONPATH=%GT_ROOT%"
)
set "PYTHONUTF8=1"

set "GT_BUNDLED=C:\Users\82072\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
set "GT_PY=%GT_ROOT%\.venv\Scripts\python.exe"

rem Fall back when .venv exists but numpy is not installed yet (setup_deps pending)
if exist "%GT_PY%" (
  "%GT_PY%" -c "import numpy" >nul 2>nul
  if errorlevel 1 (
    echo [GuitarTab] WARN: project .venv has no numpy; falling back to bundled Python. Run guitar-tab\setup_deps.cmd to install dependencies. 1>&2
    set "GT_PY=%GT_BUNDLED%"
  )
)

if not exist "%GT_PY%" set "GT_PY=%GT_BUNDLED%"
if not exist "%GT_PY%" (
  echo [GuitarTab] ERROR: no Python interpreter found. Run guitar-tab\setup_deps.cmd first. 1>&2
  exit /b 9009
)

"%GT_PY%" %*
exit /b %ERRORLEVEL%
