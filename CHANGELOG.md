# Changelog

## 1.0.2 · December 10, 2026

The source installer offers one-time setup for the optional Local and Internet traffic helper. Each AppImage can extract the helper installer and C source. The graph now shows setup instructions for the running edition when the helper is missing or lacks capture permission. This release also includes the dashboard quit and error-handling improvements from 1.0.1-dev.1.

## 1.0.1-dev.1

Added a dashboard quit shortcut and startup and exit diagnostics. An uncaught callback exception now writes the first traceback and exits cleanly, preventing overlapping fatal-error dialogs.

## 1.0.0 · December 5, 2026

First official release. LinkWatch pairs kernel-reported losses and recoveries, displays the connected switch and port from LLDP, records neighbor changes in history and CSV, and provides adapter telemetry, hardware diagnostics and live traffic graphs. [Release notes and installation instructions](RELEASE_NOTES.md)
