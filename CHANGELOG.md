# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.4.0] - 2027-01-01

### Added
- La ventana del monitor ahora es la app Rust (egui) `strata-monitor-rs.exe`: el
  systray de Python (`monitor_app.py`) la lanza a demanda, la oculta/muestra desde
  la bandeja y vigila su ciclo de vida; si falta la exe, el tray cae al fallback
  pywebview anterior. _(Ola 3 — QA/integración)_
- i18n en caliente en la ventana Rust: `lang.json` junto a la exe (6 idiomas) se
  relea cada ~3 s, así que cambiar el idioma desde el tray se refleja en ≤5 s sin
  reiniciar nada.
- El tray vigila el mtime de `config.json`: si cambia con la exe Rust corriendo, la
  relanza (la exe lee la config solo al arrancar).
- Adopción de ventana ajena: si el Popen del tray muere por el mutex de instancia
  única (ya hay una `strata-monitor-rs.exe` viva), el tray adopta esa ventana en vez
  de relanzar; `Salir` también termina la instancia adoptada.

### Changed
- `build/StrataMonitor.spec` empaqueta la exe Rust final como `datas` (onefile), de
  modo que `StrataMonitor.exe` queda autocontenido y se auto-repara si falta la exe
  junto al app.
- Despliegue: `dist/StrataMonitor.exe` + `dist/strata-monitor-rs.exe` actualizados a
  la build final (md5 exe Rust `e7eb3a2c`); backup de la exe anterior en
  `backups/StrataMonitor_pre_rust_tray_20270101.exe`.

### Fixed
- El tray ya RESTAURA la ventana cuando está minimizada: «Mostrar monitor» usaba
  `ShowWindow(SW_SHOW)`, que no restaura una ventana minimizada (hacía falta
  `SW_RESTORE`); el síntoma era un menú que parecía muerto tras minimizar con la X.
  Arreglado en `monitor_app.py` y en el binario Rust de la versión rust
  ([strata-monitor-rust-version](https://github.com/oficialdjcacho/strata-monitor-rust-version)).
- El menú de la bandeja Rust ya no se reconstruye cada 5 s (`set_menu` descartaba
  el menú abierto y perdía clics); los valores se actualizan en sitio.

## [1.3.1] - 2026-12-30

### Changed
- CPU sampling reworked for lower overhead while keeping Task-Manager parity: the
  `typeperf` _Total figure is cached for 10 s (no external process per sample) and
  the per-core bars come from psutil rescaled by `_tp_factor`; the PowerShell
  `Get-Counter` subprocess was removed. _(PR #2 — @elison-audiovisuales)_
- The `typeperf` counter path is now locale-independent (English first, Spanish
  fallback), so CPU parity with Task Manager also works on non-Spanish Windows. _(PR #2)_
- First-run language now follows the system locale (English as fallback) instead of
  always defaulting to Spanish. _(PR #2)_
- The dashboard loop idles at ~1 FPS and skips data refreshes while the window is
  hidden. _(PR #2)_

## [1.3.0] - 2026-12-30

### Added
- The initial Windows configurator is now available in 6 languages (ES/EN/FR/PT/IT/ZH),
  kept in sync with the dashboard language. _(PR #1 — @elison-audiovisuales)_

### Changed
- Dashboard rendering is capped at ~30 FPS and paused while the window is hidden,
  reducing WebView CPU/GPU usage. _(PR #1)_
- Windows CPU sampling now pauses 2 s between reads (the performance counters spawn
  external processes), which cuts the constant CPU load of the monitor. _(PR #1)_

## [1.2.0] - 2026-12-30

### Added
- First public release.
- Windows tray app (pywebview) + PWA dashboard + Android APK + elevated sensor host.
- Real-time telemetry: inference throughput (tok/s), VRAM, GPU/CPU temperatures and network.
- 6-language dashboard (ES/EN/FR/PT/IT/ZH) with an in-app selector.
- Linux build produced by GitHub Actions.