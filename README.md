# Copier Archon

[![Copier](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/copier-org/copier/master/img/badge/badge-grayscale-inverted-border-teal.json)](https://github.com/copier-org/copier)

A Copier template for reproducible, evidence-based enterprise architecture analysis. Generated projects work standalone with hand-selected Markdown and plain-text documents (`data/manifest.yml` and `data/extracted/`, with zero runtime dependency on external ETL pipelines) **and** can also consume immutable schema v2 evidence releases (such as [Pinax](https://github.com/CasperCvO/pinax) releases or snapshots built with `uv run corpus build`). Projects support quantitative Marimo exploration, C4 architecture diagrams (Mermaid & Structurizr DSL), standalone HTML notes, and formal classification-marked LaTeX reporting.

For automated document ingestion and human-gated curation workspaces, you can optionally use the companion `pinax` package / `copier-pinax` template, or convert individual PDFs/Office files with `pdf-to-md`.

## Create a project

```console
uvx copier copy <template-url-or-path> ../my-architecture-analysis
```

Copier stores generation answers in `.copier-answers.yml` (`_src_path` and `_commit`) so tagged template releases can later be applied with `copier update`. Avoid passing `.` from a local checkout — Copier records `_src_path: .` literally, which breaks later `copier update` / `copier check-update` runs (pass a Git URL or an absolute path such as `"$PWD"` instead).

In the generated project:

```console
cd ../my-architecture-analysis
uv sync
# Option A: place curated .md/.txt files in data/extracted/ (or register them in data/manifest.yml)
#   uv run corpus sync-manifest
# Option B: expose an immutable v2 release at data/corpus/ or set ARCHON_CORPUS_DIR in .env
uv run corpus info
uv run corpus catalog
uv run render-notes
latexmk -cd -pdf -interaction=nonstopmode -outdir=build reports/main.tex
```

## Develop the template

```console
uv sync
uv run pytest -q
```

`uv run pytest -q` covers template rendering across Python 3.11–3.13, YAML/JSON/TOML integrity, LaTeX escaping, and `copier update` rehearsals from `v0.1.1` and `v0.2.0` to a temporary snapshot of the worktree. For the full smoke gate that installs rendered projects, runs `pytest`, `ruff check`, `corpus info`, `render-notes`, and compiles the LaTeX report with `latexmk`:

```console
RENDERED_SMOKE=1 uv run pytest -v
```

The template deliberately has no Copier tasks. Generated projects are initialized explicitly with `uv sync`, avoiding trusted-template requirements and hidden side effects.
