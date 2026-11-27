# Copier Archon

[![Copier](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/copier-org/copier/master/img/badge/badge-grayscale-inverted-border-teal.json)](https://github.com/copier-org/copier)

A Copier template for reproducible, evidence-based enterprise architecture analysis. Generated projects consume immutable [Pinax](https://github.com/CasperCvO/pinax) v2 evidence releases read-only (with zero runtime dependency on `pinax`), support quantitative Marimo exploration, C4 architecture diagrams (Mermaid & Structurizr DSL), standalone HTML notes, and formal classification-marked LaTeX reporting.

For document ingestion and human-gated curation workspaces, use the companion `pinax` package and `copier-pinax` template.

## Create a project

```console
uv sync
uv run copier copy . ../my-architecture-analysis
```

Copier stores generation answers in `.copier-answers.yml` so tagged template releases can later be applied with `copier update`.

In the generated project:

```console
cd ../my-architecture-analysis
uv sync
# Expose a read-only Pinax release at data/corpus/ or set ARCHON_CORPUS_DIR in .env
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

`uv run pytest -q` covers template rendering across Python 3.11–3.13, YAML/JSON/TOML integrity, LaTeX escaping, and a real `copier update` rehearsal from `v0.1.1` to a temporary snapshot of the worktree. For the full smoke gate that installs rendered projects, runs `pytest`, `ruff check`, `render-notes`, and compiles the LaTeX report with `latexmk`:

```console
RENDERED_SMOKE=1 uv run pytest -v
```

The template deliberately has no Copier tasks. Generated projects are initialized explicitly with `uv sync`, avoiding trusted-template requirements and hidden side effects.
