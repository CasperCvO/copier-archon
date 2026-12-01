# Data stages

- `manifest.yml`: curated register of local inputs. Populate `sources:` to curate an explicit allow-list (with `id`, `path` / `extracted_path`, `title`, `source`, `date`, `sha256`, and optional `notes`), or run `uv run corpus sync-manifest` to discover text files under `extracted/`. When `sources:` is empty, `corpus` auto-discovers `.md`/`.markdown`/`.txt` files in `extracted/`.
- `raw/`: immutable original binary or raw inputs (for example PDFs before converting with `pdf-to-md`, logs, or benchmarks).
- `extracted/`: hand-selected or locally converted UTF-8 Markdown (`.md`, `.markdown`) and plain-text (`.txt`) documents with source locators preserved.
- `processed/`: normalized, redacted, or aggregated datasets used by analyses, including optional local v2 corpus snapshots built to `processed/corpus/` via `uv run corpus build`.
- `indices/`: reproducible local search indices and caches (for example `documents.sqlite3` FTS over `extracted/` via `just index`).
- `corpus/` (optional): read-only external v2 evidence release (such as a Pinax release containing `release.json`, `extracted/`, `indices/catalog.json`, `indices/sections.parquet`), mounted read-only or copied as an immutable snapshot. Can be overridden via `ARCHON_CORPUS_DIR` in `.env` (see `.env.example`).

Source and derived data are ignored by Git; only `manifest.yml` and placeholders are tracked.
