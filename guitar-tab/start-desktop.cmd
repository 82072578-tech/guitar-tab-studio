@echo off
setlocal EnableExtensions
rem GuitarTab Studio - portable desktop (Tkinter) launcher for Windows.

set "GT_ROOT=%~dp0"
if "%GT_ROOT:~-1%"=="\" set "GT_ROOT=%GT_ROOT:~0,-1%"
set "PYTHONPATH=%GT_ROOT%"
set "PYTHONUTF8=1"
cd /d "%GT_ROOT%"

rem Prefer pythonw (no console); fall back to py.cmd when unavailable.
rem Override with GUITARTAB_PYTHONW or GT_PYTHONW.
set "GT_PYW="
call :try_file "%GUITARTAB_PYTHONW%"
call :try_file "%GT_PYTHONW%"
if not defined GT_PYW call :try_file "%GT_ROOT%\.venv\Scripts\pythonw.exe"
if not defined GT_PYW call :try_pyw_launcher
if not defined GT_PYW call :try_pythonw
if not defined GT_PYW call :try_dsh

if defined GT_PYW (
  start "" %GT_PYW% "%GT_ROOT%\desktop.py" %*
  exit /b 0
)

echo [GuitarTab] pythonw was not found; starting desktop app with console Python.
call "%GT_ROOT%\py.cmd" "%GT_ROOT%\desktop.py" %*
exit /b %ERRORLEVEL%

:try_file
if defined GT_PYW exit /b 0
if "%~1"=="" exit /b 0
if exist "%~1" set GT_PYW="%~1"
exit /b 0

:try_pyw_launcher
where pyw.exe >nul 2>nul
if errorlevel 1 exit /b 0
set "GT_PYW=pyw.exe -3"
exit /b 0

:try_pythonw
where pythonw.exe >nul 2>nul
if errorlevel 1 exit /b 0
set "GT_PYW=pythonw.exe"
exit /b 0

:try_dsh
for /d %%D in ("%USERPROFILE%\.dsh\dsh-runtimes\*\dependencies\python") do (
  if exist "%%~D\pythonw.exe" set GT_PYW="%%~D\pythonw.exe"
)
exit /b 0
