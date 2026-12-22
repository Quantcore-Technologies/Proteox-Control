@echo off
rem Smoke-test a running gateway. Usage: check.cmd [base URL]   default http://127.0.0.1:8097
rem Use the proteox.quantcore.co.uk URL from a viewing PC to confirm the hosts entry works.
setlocal
set "BASE=%~1"
if "%BASE%"=="" set "BASE=http://127.0.0.1:8097"
for %%P in (/healthz /api/health /api/limits /) do (
  curl.exe --noproxy "*" -s -o nul -m 10 -w "%%P -> HTTP %%{http_code}  %%{time_total}s\n" "%BASE%%%P"
)
echo.
echo --- /api/live (first 600 chars)
curl.exe --noproxy "*" -s -m 10 "%BASE%/api/live" > "%TEMP%\fg-live.json"
powershell -NoProfile -Command "$t=Get-Content -Raw '%TEMP%\fg-live.json'; $t.Substring(0,[Math]::Min(600,$t.Length))"
echo.
echo Open %BASE%/ in a browser.
endlocal
