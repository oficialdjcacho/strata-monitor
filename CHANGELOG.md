# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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