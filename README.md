# Strata Monitor

A lightweight, self-hosted dashboard and Windows tray app for monitoring a local
LLM inference server (OpenAI-compatible / Strata). Real-time throughput,
VRAM / RAM / GPU / CPU metrics, per-socket CPU temperatures, and an Android
companion — all served locally, no cloud.

![Dashboard](docs/screenshots/dashboard.png)

## Features

- **PWA dashboard** — throughput (tok/s, prefill/decode), VRAM, RAM, GPU
  (temp / power / util), per-core CPU, a live neural-network activity graph and
  request history. Installable as a Progressive Web App.
- **Windows tray app** — single-process tray icon (pystray) with a compact
  always-on-top window (pywebview / WebView2). Hidden from the taskbar; the
  right-click menu shows whichever metrics you pick (CPU / GPU temperature,
  free VRAM / RAM, LLM RAM / VRAM, engine state). Closing the window hides it
  to the tray (*Show monitor* brings it back).
- **Multilingual** — English, Español, 中文, Français, Português and Italiano.
  Switch from the tray icon (*Idioma ▸*) or the dashboard settings (⚙); the
  choice is saved to `lang.json` and shared between tray and dashboard.
- **Per-socket CPU temperatures** — via an embedded, elevated sensor host
  (`StrataSensorHost`, LibreHardwareMonitor) running as a Windows scheduled
  task, so temperatures keep working even when the LLM engine is down.
- **Android companion** — a small WebView app to view the dashboard from your
  phone on the LAN (enter the monitor's address once).

## Architecture

| Piece | Tech | Role |
|---|---|---|
| `monitor_app.py` | Python (pystray + pywebview) | Tray app + HTTP server + tkinter configurator |
| `server.py` | Python (`http.server` + psutil) | Serves the PWA, proxies / normalizes `/metrics` |
| `index.html` + PWA files | HTML / JS / CSS | The dashboard |
| `sensor_host/` | C# (.NET, LibreHardwareMonitor) | Elevated CPU-temperature source (Windows) |
| `apk/` | Android WebView (no Gradle) | Phone companion |

## Installation

### Windows (prebuilt)

Download **`StrataMonitor.exe`** from the Releases page and run it. It lives in
the system tray; open the dashboard at <http://localhost:8082> (right-click the
tray icon → *Mostrar monitor* / *Show monitor*).

> **CPU temperatures** need a separate one-time sensor install — see
> [CPU temperatures (Windows)](#cpu-temperatures-windows).

### Android

Install **`StrataMonitor.apk`** from the Releases page, open it, tap the gear
(⚙) and enter the monitor's address (e.g. `http://192.168.1.x:8082`).

### Linux

There is **no prebuilt Linux binary**: the tray / sensor components are
Windows-only and PyInstaller cannot cross-compile. Build from source on a Linux
machine (below), or let the included **GitHub Actions** workflow produce a
Linux build for you.

## Configuration

The app reads `config.json` next to the executable (see `config.example.json`):

```json
{ "llm_url": "http://127.0.0.1:8081", "port": 8082 }
```

- `llm_url` — your OpenAI-compatible LLM server.
- `port` — the monitor's HTTP port.

> **Network / security:** the server listens on `0.0.0.0:<port>` (default 8082)
> so the Android companion and other LAN devices can reach it. There is **no
> authentication** — run it on a trusted LAN only and do not port-forward it to
> the internet.

## CPU temperatures (Windows)

Per-socket temperatures come from an elevated sensor host (`StrataSensorHost`,
built on LibreHardwareMonitor) that `server.py` reads at
`http://127.0.0.1:8086/temps`. Reading CPU sensors (MSR/ring0) needs admin
rights, so it runs as a Windows scheduled task at logon with highest privileges.

**Prebuilt (easiest):** download `StrataSensorHost-<ver>-windows.zip` from the
Releases page, extract it, then in that folder run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install-sensor-host.ps1
```

Accept the UAC prompt. The installer copies the host to
`%ProgramFiles%\StrataMonitor\sensor`, registers the logon task and — if the
**.NET 8 Runtime** is missing — installs it via `winget` (otherwise it opens the
download page). Remove it the same way with `uninstall-sensor-host.ps1`.

Needs Windows 10/11 x64 + the .NET 8 Runtime (auto-installed). Without the
sensor host the rest of the dashboard still works — only the CPU-temperature
cards stay empty.

<details>
<summary>Build from source instead</summary>

`sensor_host/` holds the C# source (`Program.cs`, `.csproj`, net8.0). Build with
the .NET SDK after pointing the `LibreHardwareMonitorLib` reference at your own
copy of the DLL, then run the installer scripts above against the build output.
</details>

## Building from source

Requirements: Python 3.11+, then `pip install pystray pywebview psutil pillow
pyinstaller`.

- **Windows exe:** `pyinstaller build/StrataMonitor.spec`
- **Linux exe:** `pyinstaller --onefile --windowed monitor_app.py`
  (dashboard works; CPU temperatures need a Linux sensor equivalent)
- **APK:** `apk/build_apk.sh` (needs Android SDK build-tools + a JDK)

## Rust version

The Windows tray, the HTTP server and the dashboard window are being migrated
to native Rust binaries (window app + unified tray/server) with full
APK/PWA compatibility: **[strata-monitor-rust-version](https://github.com/oficialdjcacho/strata-monitor-rust-version)**.
This repository remains the source of truth for the HTML dashboard, the APK
and the Python reference server.

## License

MIT — see [LICENSE](LICENSE).