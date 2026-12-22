@echo off
rem Locates the Python to use and sets PY. Order: %FG_PYTHON%, conda env "fridge-gateway", py -3, python.
if defined FG_PYTHON ( set "PY=%FG_PYTHON%" & goto :eof )
if exist "%LOCALAPPDATA%\miniconda3\envs\fridge-gateway\python.exe" ( set "PY=%LOCALAPPDATA%\miniconda3\envs\fridge-gateway\python.exe" & goto :eof )
if exist "C:\ProgramData\miniconda3\envs\fridge-gateway\python.exe" ( set "PY=C:\ProgramData\miniconda3\envs\fridge-gateway\python.exe" & goto :eof )
if exist "%USERPROFILE%\miniconda3\envs\fridge-gateway\python.exe" ( set "PY=%USERPROFILE%\miniconda3\envs\fridge-gateway\python.exe" & goto :eof )
where py >nul 2>nul && ( set "PY=py -3" & goto :eof )
set "PY=python"
