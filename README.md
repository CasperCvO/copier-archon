# Copier Archon

[![Copier](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/copier-org/copier/master/img/badge/badge-grayscale-inverted-border-teal.json)](https://github.com/copier-org/copier)

A Copier template for reproducible, evidence-based enterprise architecture analysis. Generated projects support mixed document collections, performance logs, Marimo analysis, local full-text indexing, agent-assisted review, and LaTeX reporting.

## Create a project

```powershell
uv sync
uv run copier copy . ..\my-architecture-analysis
```

Copier stores generation answers in the project so tagged template releases can later be applied with `copier update`.

## Develop the template

```powershell
uv sync
uv run pytest
```

The template deliberately has no Copier tasks. Generated projects are initialized explicitly with `uv sync`, avoiding trusted-template requirements and hidden side effects.
