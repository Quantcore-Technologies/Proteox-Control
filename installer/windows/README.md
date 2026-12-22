# Windows installer

`build.ps1` makes `dist\FridgeGateway-Setup-<version>.exe`. It is one file of about 19 MB holding:

- the gateway (`backend/fridge_gateway`, `config/systems`, `config/flow`, `tools`);
- the dashboard (`web/`);
- Python 3.13 (the official embeddable build) with autobahn and its packages;
- the service host `FridgeGatewayService.exe`.

```powershell
powershell -ExecutionPolicy Bypass -File installer\windows\build.ps1
```

- **Requirements:** internet the first time, for python.org and PyPI. Downloads are cached in `cache\`.
- **Compiler:** the C# compiler that ships with Windows (.NET Framework 4). No Visual Studio, WiX or admin rights are needed.
- **Python for pip:** the conda env `fridge-gateway`, or `-Python <path>`. It is used only to download the wheels.
- **Pinned packages:** the gateway's dependencies are pinned in `build.ps1` to the versions tested with the gateway.

| File | What it is |
|---|---|
| `Setup.cs` | The wizard and the silent installer: Gateway PC, Viewing PC, Remove. Command-line options are at the top. |
| `FridgeGatewayService.cs` | The service host: runs and restarts the gateway, logs, and serves port 80 through http.sys. |
| `setup.manifest` | Asks for administrator rights. |
| `build.ps1` | Downloads, stages, checks the bundled Python, and compiles both programs. |

Testing without admin rights or system changes:

```powershell
build.ps1 -TestBuild -Out $env:TEMP\setup-test.exe
& $env:TEMP\setup-test.exe /nosystem /screenshots=$env:TEMP\shots       # every wizard page as PNG
& $env:TEMP\setup-test.exe /quiet /nosystem /dir=$env:TEMP\fg /upstream=8098
& $env:TEMP\fg\FridgeGatewayService.exe $env:TEMP\fg\backend --console --upstream 8098 --http-prefix http://localhost:8099/
```

`/nosystem` copies files, writes settings and runs the test refresh. It does not touch the service, firewall, hosts file, ACLs or registry.
