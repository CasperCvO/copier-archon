# Data stages

- `raw/`: immutable source logs, presentations, exported email, and related source files.
- `extracted/`: text or Markdown produced from raw documents with source locators preserved.
- `processed/`: normalized, redacted, or aggregated datasets used by analyses.
- `indices/`: reproducible local search indices and caches.

Register every source in `manifest.yml` with a stable identifier, original filename, media type, acquisition date, classification, SHA-256 checksum, and optional notes. Source and derived data are ignored by Git; only the manifest and placeholders are tracked.
