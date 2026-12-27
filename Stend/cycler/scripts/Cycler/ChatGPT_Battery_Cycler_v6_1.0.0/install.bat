@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 (
  set "PYTHON=python"
) else (
  set "PYTHON=py -3"
)
%PYTHON% -c "import sys; assert sys.version_info >= (3,11), 'Python 3.11+ required'"
if errorlevel 1 goto fail
%PYTHON% -m venv .venv
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail
if exist "dist\battery_cycler-1.0.0-py3-none-any.whl" (
  ".venv\Scripts\python.exe" -m pip install --no-deps "dist\battery_cycler-1.0.0-py3-none-any.whl"
) else (
  ".venv\Scripts\python.exe" -m pip install --no-deps .
)
if errorlevel 1 goto fail
echo Installed. Edit config.json: set the real serial port and replace BOTH example passwords, then run run.bat.
exit /b 0
:fail
echo Installation failed. Make sure Python 3.11+ and Internet access for dependency installation are available.
exit /b 1
