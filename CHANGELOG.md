# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### UI 0.1.2

- Held Australian first-contact drafts with unverified recipients or changed addresses for individual review in the send queue. Existing sent requests retain their follow-up workflow.
- Enabled exact-key selection of platform forms in CLI and MCP while retaining Australian confirmation checks.
- Tested offline directory regeneration and optional evidence URLs alongside historical entries.
- Added seven Australian directory entries with evidence links and separate identities from overseas companies.
- Added English and French jurisdiction filters and individual confirmation for unverified Australian targets.
- Unified targeting across previews, email drafts, forms, CLI, MCP and scheduled batches. Form generation now respects the preview name filter.
- Clarified marketing suppression and conditional destruction or de-identification under APP 7 and APP 11.

## [1.0.0] - 2026-11-28

### Added

- Local Flask/Waitress web UI in `fdb_web/`, serving an ES-module frontend
  with no CDN, no external font and no telemetry.
- Screens for the dashboard, profile and jurisdiction, brokers, requests,
  sending, web forms, replies and escalation, mailbox reading and settings.
- Shared service layer (`fdb_ui_service.py`) over the upstream CLI, reading
  and writing the same `state.json` and `outbox`.
- Additive Swiss nLPD/LPD jurisdiction, with the FDPIC as regulator and an
  operational 30-day deadline.
- Persistent UI access token in `FDB_HOME/ui_token` (mode `0600`), reused
  across restarts and container recreations.
- SMTP/IMAP servers editable from the Settings screen, stored in
  `FDB_HOME/mail.json` (mode `0600`), without ever storing the app password.
- Internal APScheduler routine equivalent to `auto`, without sending email
  and without reading the mailbox.
- Cross-process `flock` shared by the UI and the MCP server, so both can write
  `state.json` without overwriting each other.
- Docker image on `python:3.12-slim`, non-root `app`, `HEALTHCHECK`,
  read-only root filesystem, `/app/data` volume and preserved MIT licence.
- `docker compose` runtime service using the published GHCR image, plus an
  on-demand `fdb-mcp` service sharing the same volume.
- GitHub Actions workflow: tests and preflight on every push and pull request,
  multi-arch `linux/amd64`/`linux/arm64` publish to GHCR on `main` and `v*`
  tags, GitHub Actions cache, provenance, SBOM and keyless cosign signature.
- `scripts/preflight.py` checking Python version, dependencies, required
  files, JSON schemas, nLPD support, state file, data directory, port,
  Dockerfile, Compose, CI workflow and the running instance.
- Documentation: `docs/UI.md`, `docs/DOCKER.md`, `docs/MCP.md`, `docs/CI.md`.

### Security

- Token required on every `/api/*` route except `/api/health`, plus Host and
  Origin checks and a strict Content Security Policy.
- The SMTP app password is never written to disk; it is asked at send time or
  read from `FDB_SMTP_PASS`.
- No identity document is ever uploaded, no broker link is opened and no
  CAPTCHA is bypassed.

[Unreleased]: https://github.com/lolo1580/f-ck_data_brokers_UI/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/lolo1580/f-ck_data_brokers_UI/releases/tag/v1.0.0
