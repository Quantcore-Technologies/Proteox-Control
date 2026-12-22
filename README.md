<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="web/assets/brand/proteox-control-logo-dark.png">
    <img src="web/assets/brand/proteox-control-logo.png" alt="ProteoX Control" height="90">
  </picture>
</p>

# Proteox Control

Monitoring, and opt-in control, for an Oxford Instruments Proteox dilution refrigerator.

A small Python gateway reads the fridge from three places:
- oi.DECS
- the existing SD2 dashboard and history API
- the chilled-water sensor

It logs the readings and serves a web dashboard to the lab network. Out of the box it only reads.

**Control** is off until an administrator switches it on in `gateway.json` and adds the `API_Controller_1` password to `.private\decs_control.env`. Then a logged-in user can claim control and operate:
- valves AV-01…AV-08, with a timed pulse mode;
- pumps CP-01, FP-01, TP-01 and PTR-01;
- the heaters;
- the fridge state.

OVC-AV-01 is never operated, and AV-07 is locked by default. The steps, including how to restart the service, are in [backend/README.md › Operating the fridge](backend/README.md#operating-the-fridge-control).

![Dashboard](docs/screenshots/dashboard.png)

| Schematic | 3D |
|---|---|
| ![Schematic](docs/screenshots/schematic.png) | ![3D](docs/screenshots/3d.png) |

## Install

**Windows:** download `FridgeGateway-Setup-<version>.exe` from Releases and run it as administrator.
- Choose **Gateway PC** on the machine on the fridge network.
- Choose **Viewing PC** on any other machine that should open the dashboard.

**Linux** (Debian, Ubuntu or Raspberry Pi OS): unpack `fridge-gateway-<version>-linux.tar.gz` and run:

```
sudo bash fridge-gateway-<version>/backend/scripts/linux/setup.sh
```

The dashboard is then at `http://<gateway-pc>/`, or at the host name you chose during setup.

## Layout

```
backend/     gateway (Python 3.13 + autobahn), config, tools, tests
web/         dashboard served at /, with the schematic and 3D views in web/concepts/
installer/   Windows setup.exe and Linux package build
docs/        deployment, testing, API mapping, operating limits
```

## Build

To make a release, push a tag that matches `version.txt`:

```
git tag proteox-control-v<version>
git push origin proteox-control-v<version>
```

The tag runs [proteox-control.yml](../.github/workflows/proteox-control.yml). It publishes the Windows installer, the Linux archive and `SHA256SUMS` as a GitHub release.

To build locally, from this folder:

```
powershell -ExecutionPolicy Bypass -File installer\windows\build.ps1
bash installer/linux/package.sh
```

## Docs

- [DEV.md](DEV.md): development setup and adapting the project to another fridge
- [docs/DEPLOY.md](docs/DEPLOY.md): installing on the gateway PC and viewing PCs
- [docs/TESTING.md](docs/TESTING.md)
- [backend/README.md](backend/README.md): gateway, API and service
- [docs/API-MAPPING.md](docs/API-MAPPING.md), [docs/LIMITS.md](docs/LIMITS.md)
