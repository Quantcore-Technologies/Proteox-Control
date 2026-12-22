@echo off
rem Tests, in increasing order of contact with the real system (all read-only):
rem   test.cmd          1) unit tests (no network)   2) one live refresh, prints a summary
rem   test.cmd decs     3) also the bounded DECS session test (needs .private\decsvisa.env + fridge LAN)
setlocal
cd /d "%~dp0..\.."
call "%~dp0_python.cmd"
echo === 1/3 unit tests
%PY% -m unittest discover -s tests -t . || goto :fail
echo === 2/3 one live refresh (GET only)
%PY% -m fridge_gateway --config config\gateway.json --once || goto :fail
if /i "%~1"=="decs" (
  echo === 3/3 DECS read-only session probe
  %PY% tools\decs_probe.py --config config\gateway.json --cycles 2 || goto :fail
) else (
  echo === 3/3 skipped ^(run "test.cmd decs" to test the direct DECS session^)
)
echo ALL PASSED
exit /b 0
:fail
echo FAILED - see output above
exit /b 1
