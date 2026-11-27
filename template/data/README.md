# Data stages

- `corpus/`: read-only Pinax evidence release (`release.json`, `extracted/`, `indices/catalog.json`, `indices/visuals.json`, `indices/sections.parquet`), mounted read-only or copied as an immutable snapshot. Can be overridden via `ARCHON_CORPUS_DIR` in `.env` (see `.env.example`).
- `raw/`: immutable supplemental source logs, benchmarks, or non-Pinax inputs.
- `extracted/`: supplemental text or Markdown extractions with source locators preserved.
- `processed/`: normalized, redacted, or aggregated datasets used by analyses.
- `indices/`: reproducible local search indices and caches (for example SQLite FTS over supplemental local Markdown).

Register supplemental local sources in `manifest.yml` with a stable identifier, original filename, media type, acquisition date, classification, SHA-256 checksum, and optional notes. Source and derived data are ignored by Git; only `manifest.yml` and placeholders are tracked.
