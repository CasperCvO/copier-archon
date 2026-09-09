---
name: analyze-evidence
description: Review architecture findings for traceability, evidence quality, and calibrated certainty
argument-hint: "[draft or claim]"
allowed-tools:
  - read
  - grep
  - glob
triggers:
  - user
  - model
---

Review the requested analysis using `AGENTS.md`, `.agents/context/`, and `data/manifest.yml`.

Produce:

1. a claim-to-evidence table with exact source locators;
2. a list of unsupported or overstated claims;
3. conflicts, missing baselines, and data-quality limitations;
4. revised wording that separates observations, interpretations, assumptions, and recommendations;
5. a short list of the highest-value next evidence to collect.

Never infer a fact that is absent from the available evidence. Preserve the project's confidentiality classification and avoid reproducing unnecessary personal or secret data.
