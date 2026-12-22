@echo off
rem Run the gateway in the foreground (Ctrl+C to stop). Optional arg: config path.
setlocal
cd /d "%~dp0..\.."
call "%~dp0_python.cmd"
set "CFG=%~1"
if "%CFG%"=="" set "CFG=config\gateway.json"
if not exist "%CFG%" copy /y config\gateway.example.json "%CFG%" >nul
echo Using %PY%  config %CFG%
%PY% -m fridge_gateway --config "%CFG%"
endlocal
