@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
if defined SKILLDECK_PYTHON goto envpython
if exist ".venv\Scripts\python.exe" goto venvpython
where python.exe >nul 2>nul || goto missing
set "PZ=python.exe"
set "PZW=pythonw.exe"
goto launch
:envpython
set "PZ=%SKILLDECK_PYTHON%"
if not exist "%PZ%" goto missing
for %%I in ("%PZ%") do set "PZW=%%~dpIpythonw.exe"
goto launch
:venvpython
set "PZ=%CD%\.venv\Scripts\python.exe"
set "PZW=%CD%\.venv\Scripts\pythonw.exe"
:launch
if "%~1"=="--check" goto check
start "" "%PZW%" -I -B -X utf8 "hosts\launch.pyw"
exit /b 0
:check
"%PZ%" -I -B -X utf8 "hosts\launch.pyw" --self-test
exit /b %errorlevel%
:missing
echo Python 3.13 or compatible local environment required. See README.md.
exit /b 1
