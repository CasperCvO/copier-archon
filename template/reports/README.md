# Report

Edit the section files in `reports/sections/` and build from the repository root with:

```console
just build-report
```

Or run `latexmk` directly:

```console
latexmk -cd -pdf -interaction=nonstopmode -outdir=build reports/main.tex
```

## Conventions

- **Citations:** use `\citeevidence{doc_id}{locator}` (for example `\citeevidence{local:overview.md}{page 3}` or `\citeevidence{ea:doc.pdf}{page 3}`) for every material claim.
- **Tables:** `booktabs`, `tabularx`, and `longtable` are preloaded in `reports/main.tex`.
- **Evidence register:** export the active corpus register (corpus digest + catalog table, whether local or v2 release) before building:

  ```console
  just export-register
  ```

  This writes `analysis/outputs/tables/evidence-register.tex`, which `reports/main.tex` automatically includes in Appendix A.
- **Diagrams:** include exported C4 figures from `analysis/outputs/figures/`:

  ```latex
  \includegraphics[width=\linewidth]{../analysis/outputs/figures/system-context.pdf}
  ```

Generated files are written to `reports/build/` and ignored by Git.
