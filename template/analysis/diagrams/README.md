# Architecture diagrams (C4)

Store source diagrams under `analysis/diagrams/` and export report-ready figures (SVG, PDF, or PNG) to `analysis/outputs/figures/` so both `reports/main.tex` and `docs/` HTML notes can embed them cleanly.

## Supported formats

### Mermaid (`.mmd`)

Example (`system-context.mmd` uses `C4Context`). Export with [Mermaid CLI](https://github.com/mermaid-js/mermaid-cli) (`mmdc`):

```console
mmdc -i analysis/diagrams/system-context.mmd -o analysis/outputs/figures/system-context.svg
mmdc -i analysis/diagrams/system-context.mmd -o analysis/outputs/figures/system-context.pdf
```

### Structurizr DSL (`.dsl`)

Example (`workspace.dsl` defines a System Context and Container model). Export with [Structurizr CLI](https://docs.structurizr.com/cli):

```console
structurizr-cli export -workspace analysis/diagrams/workspace.dsl -format mermaid -output analysis/scratch/structurizr
```

Or run `just export-diagrams` to export `.mmd` and `.dsl` sources automatically when `mmdc` / `structurizr-cli` are installed.

## Embedding exported figures

- **In LaTeX (`reports/sections/*.tex`):**
  ```latex
  \includegraphics[width=\linewidth]{../analysis/outputs/figures/system-context.pdf}
  ```
- **In HTML notes (`docs/notes/*.md` or `docs/drafts/*.md`):**
  ```markdown
  ![System context](../../analysis/outputs/figures/system-context.svg)
  ```
