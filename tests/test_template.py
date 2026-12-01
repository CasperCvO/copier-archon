import json
import os
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest
import yaml
from copier import run_copy, run_update

REPO_ROOT = Path(__file__).resolve().parents[1]

ANSWERS = {
    "project_name": "System Performance Review",
    "project_slug": "system_performance_review",
    "project_description": 'Performance and architecture "evidence" review',
    "author_name": 'Test "Analyst"',
    "organization_name": "Test Architecture Office",
    "confidentiality": "internal",
    "python_version": "3.12",
}


def render(tmp_path: Path, data: dict, name: str = "rendered") -> Path:
    destination = tmp_path / name
    run_copy(
        str(REPO_ROOT),
        destination,
        data=data,
        defaults=True,
        unsafe=False,
        vcs_ref="HEAD",
    )
    return destination


def read_pyproject(destination: Path) -> dict:
    return tomllib.loads((destination / "pyproject.toml").read_text(encoding="utf-8"))


def git(repo: Path, *args: str) -> None:
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Template Test",
            "-c",
            "user.email=template-test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize("python_version", ["3.11", "3.12", "3.13"])
def test_template_renders_ea_project_across_python_versions(
    tmp_path: Path, python_version: str
) -> None:
    destination = render(
        tmp_path, {**ANSWERS, "python_version": python_version}, f"py-{python_version}"
    )

    pyproject = read_pyproject(destination)
    assert pyproject["project"]["name"] == "system-performance-review"
    assert pyproject["project"]["requires-python"] == f">={python_version}"
    assert pyproject["project"]["authors"][0]["name"] == 'Test "Analyst"'
    assert (destination / ".python-version").read_text(encoding="utf-8").strip() == python_version
    assert pyproject["tool"]["ruff"]["target-version"] == f"py{python_version.replace('.', '')}"

    deps = pyproject["project"]["dependencies"]
    assert any(dep.startswith("markdown>=") for dep in deps)
    assert not any("pinax" in dep or "pdf-to-md" in dep for dep in deps)
    scripts = pyproject["project"]["scripts"]
    assert scripts["corpus"] == "system_performance_review.corpus:main"
    assert scripts["render-notes"] == "system_performance_review.notes:main"
    assert "document-etl" not in scripts

    uv_cfg = pyproject["tool"]["uv"]
    assert uv_cfg.get("exclude-newer") == "2026-09-02T00:00:00Z"
    assert "sources" not in uv_cfg

    slug_dir = destination / "src/system_performance_review"
    assert (slug_dir / "__init__.py").is_file()
    assert (slug_dir / "corpus.py").is_file()
    assert (slug_dir / "corpus_local.py").is_file()
    assert (slug_dir / "notes.py").is_file()
    assert (slug_dir / "loaders.py").is_file()
    assert not (slug_dir / "etl").exists()

    assert (destination / ".env.example").is_file()
    assert (destination / "analysis/diagrams/README.md").is_file()
    assert (destination / "analysis/diagrams/system-context.mmd").is_file()
    assert (destination / "analysis/diagrams/workspace.dsl").is_file()
    assert not (destination / "analysis/notebooks/triage.py").exists()
    assert not (destination / "analysis/notebooks/review.py").exists()

    assert (destination / "tests/test_corpus.py").is_file()
    assert (destination / "tests/test_notes.py").is_file()
    assert (destination / "tests/test_loaders.py").is_file()
    assert (destination / "tests/test_metrics.py").is_file()
    assert not (destination / "tests/test_etl.py").exists()

    # data/corpus must not exist as a tracked directory so bind mounts/copies work cleanly.
    assert not (destination / "data/corpus").exists()
    data_ignore = (destination / "data/.gitignore").read_text(encoding="utf-8").splitlines()
    assert "corpus" in data_ignore and "corpus/**" in data_ignore


def test_ea_persona_justfile_and_context_files(tmp_path: Path) -> None:
    destination = render(tmp_path, ANSWERS)

    justfile = (destination / "justfile").read_text(encoding="utf-8")
    for recipe in (
        "corpus-info:",
        "corpus-catalog",
        "corpus-sections",
        "corpus-slice",
        "sync-manifest",
        "build-corpus",
        "export-register:",
        "build-notes:",
        "export-diagrams:",
        "build-report:",
    ):
        assert recipe in justfile
    assert "triage:" not in justfile and "review:" not in justfile

    agents_md = (destination / "AGENTS.md").read_text(encoding="utf-8")
    assert "enterprise architecture analyst" in agents_md
    assert "handoff.schema.json" in agents_md
    assert "uv run corpus" in agents_md
    assert "baseline_kpis.yml" in agents_md

    skill_md = (destination / ".agents/skills/analyze-evidence/SKILL.md").read_text(
        encoding="utf-8"
    )
    assert "indices/catalog.json" in skill_md
    assert "handoff.schema.json" in skill_md
    assert "document-etl" not in skill_md


def test_template_rejects_python_keywords_as_slugs(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="not a keyword"):
        run_copy(
            str(REPO_ROOT),
            tmp_path / "invalid",
            data={**ANSWERS, "project_slug": "class"},
            defaults=True,
            unsafe=False,
            vcs_ref="HEAD",
        )


def test_every_rendered_structured_file_parses(tmp_path: Path) -> None:
    destination = render(tmp_path, ANSWERS)
    checked = 0
    for path in destination.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix in {".yml", ".yaml"}:
            yaml.safe_load(path.read_text(encoding="utf-8"))
            checked += 1
        elif path.suffix == ".json":
            json.loads(path.read_text(encoding="utf-8"))
            checked += 1
        elif path.suffix == ".toml":
            tomllib.loads(path.read_text(encoding="utf-8"))
            checked += 1
    assert checked >= 7

    context = yaml.safe_load(
        (destination / ".agents/context/project.yml").read_text(encoding="utf-8")
    )
    assert context["project_name"] == "System Performance Review"
    assert context["description"] == 'Performance and architecture "evidence" review'
    assert context["organization"] == "Test Architecture Office"
    assert context["classification"] == "internal"

    kpis = yaml.safe_load(
        (destination / ".agents/context/baseline_kpis.yml").read_text(encoding="utf-8")
    )
    assert kpis == {"kpis": []}

    glossary = yaml.safe_load(
        (destination / ".agents/context/glossary.yml").read_text(encoding="utf-8")
    )
    assert glossary == {"terms": []}

    manifest = yaml.safe_load(
        (destination / "data/manifest.yml").read_text(encoding="utf-8")
    )
    assert manifest["project"] == "System Performance Review"
    assert manifest["classification"] == "internal"

    answers = yaml.safe_load(
        (destination / ".copier-answers.yml").read_text(encoding="utf-8")
    )
    assert answers["project_name"] == "System Performance Review"
    assert "document_etl" not in answers


def test_latex_escaping_and_ea_report_macros(tmp_path: Path) -> None:
    destination = render(
        tmp_path,
        {
            **ANSWERS,
            "project_name": "Audit & Risk_50%",
            "organization_name": "Org #1 $EC",
            "author_name": "Analyst \\ Example",
            "project_description": "Reviewed A&B dimensions.",
        },
        "latex",
    )
    tex = (destination / "reports/main.tex").read_text(encoding="utf-8")
    assert r"\title{Audit \& Risk\_50\%}" in tex
    assert r"Org \#1 \$EC" in tex
    assert r"\textbackslash{}" in tex
    assert r"\usepackage{fancyhdr}" in tex
    assert r"\usepackage{tabularx}" in tex
    assert r"\usepackage{longtable}" in tex
    assert r"\newcommand{\citeevidence}" in tex
    assert "release\\_digest" in tex
    assert "Classification: INTERNAL" in tex

    findings = (destination / "reports/sections/findings.tex").read_text(encoding="utf-8")
    assert r"\citeevidence" in findings
    assert r"\begin{tabularx}" in findings

    summary = (
        destination / "reports/sections/executive-summary.tex"
    ).read_text(encoding="utf-8")
    assert r"Reviewed A\&B dimensions." in summary.splitlines()


def _snapshot_template_repo(tmp_path: Path, tag: str = "v0.3.0") -> Path:
    tpl = tmp_path / "tpl-src"
    subprocess.run(
        ["git", "clone", str(REPO_ROOT), str(tpl)], check=True, capture_output=True
    )
    for name in ("template", "macros"):
        source = REPO_ROOT / name
        target = tpl / name
        if target.exists():
            shutil.rmtree(target)
        if source.exists():
            shutil.copytree(source, target)
    shutil.copy2(REPO_ROOT / "copier.yml", tpl / "copier.yml")
    git(tpl, "add", "-A")
    git(tpl, "commit", "--allow-empty", "-m", f"test-only {tag} snapshot")
    git(tpl, "tag", "-f", tag)
    return tpl


def _assert_clean_update(fixture: Path) -> None:
    for path in fixture.rglob("*"):
        if path.is_file() and ".git" not in path.parts:
            assert path.suffix != ".rej", f"reject file left by update: {path}"
            if path.suffix in {".md", ".yml", ".yaml", ".tex", ".py", ".toml"}:
                content = path.read_text(encoding="utf-8", errors="replace")
                assert "<<<<<<<" not in content, f"conflict markers in {path}"
                assert ">>>>>>>" not in content


def test_copier_update_from_v0_1_1_preserves_user_state(tmp_path: Path) -> None:
    tpl = _snapshot_template_repo(tmp_path, tag="v0.3.0")

    fixture = tmp_path / "fixture"
    run_copy(
        str(tpl),
        fixture,
        data={
            "project_name": "Rehearsal Analysis",
            "project_slug": "rehearsal_analysis",
            "project_description": "Update rehearsal project",
            "author_name": "Rehearsal Analyst",
            "organization_name": "Rehearsal Org",
            "confidentiality": "internal",
            "python_version": "3.12",
        },
        defaults=True,
        unsafe=False,
        vcs_ref="v0.1.1",
    )
    subprocess.run(["git", "init"], cwd=fixture, check=True, capture_output=True)
    git(fixture, "add", "-A")
    git(fixture, "commit", "-m", "v0.1.1 fixture")

    manifest = fixture / "data/manifest.yml"
    populated = manifest.read_text(encoding="utf-8").replace(
        "sources: []",
        "sources:\n  - id: q1\n    notes: curated evidence",
    )
    manifest.write_text(populated, encoding="utf-8")
    parsed_populated = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    assert parsed_populated["sources"] == [
        {"id": "q1", "notes": "curated evidence"}
    ]
    outputs = fixture / "analysis/outputs"
    outputs.mkdir(parents=True, exist_ok=True)
    (outputs / "draft-findings.md").write_text("user findings\n", encoding="utf-8")
    raw = fixture / "data/raw/evidence.pdf"
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_bytes(b"%PDF-1.4 user raw")
    sentinel = fixture / "data/state-sentinel.txt"
    sentinel.write_text("runtime state\n", encoding="utf-8")

    git(fixture, "add", "-A")
    git(fixture, "commit", "-m", "user-populated state")

    run_update(fixture, vcs_ref="v0.3.0", defaults=True, unsafe=False, overwrite=True)

    assert yaml.safe_load(manifest.read_text(encoding="utf-8")) == parsed_populated
    assert (outputs / "draft-findings.md").read_text(encoding="utf-8") == "user findings\n"
    assert raw.read_bytes() == b"%PDF-1.4 user raw"
    assert sentinel.read_text(encoding="utf-8") == "runtime state\n"

    # New EA Archon files landed cleanly.
    assert (fixture / "src/rehearsal_analysis/corpus.py").is_file()
    assert (fixture / "src/rehearsal_analysis/corpus_local.py").is_file()
    assert (fixture / "src/rehearsal_analysis/notes.py").is_file()
    assert (fixture / ".env.example").is_file()
    assert (fixture / "analysis/diagrams/system-context.mmd").is_file()

    _assert_clean_update(fixture)

    answers = yaml.safe_load(
        (fixture / ".copier-answers.yml").read_text(encoding="utf-8")
    )
    assert "document_etl" not in answers
    assert answers["project_name"] == "Rehearsal Analysis"


def test_copier_update_from_v0_2_0_preserves_user_state(tmp_path: Path) -> None:
    tpl = _snapshot_template_repo(tmp_path, tag="v0.3.0")

    fixture = tmp_path / "fixture-v020"
    run_copy(
        str(tpl),
        fixture,
        data={
            "project_name": "Rehearsal Analysis",
            "project_slug": "rehearsal_analysis",
            "project_description": "Update rehearsal project",
            "author_name": "Rehearsal Analyst",
            "organization_name": "Rehearsal Org",
            "confidentiality": "internal",
            "python_version": "3.12",
        },
        defaults=True,
        unsafe=False,
        vcs_ref="v0.2.0",
    )
    subprocess.run(["git", "init"], cwd=fixture, check=True, capture_output=True)
    git(fixture, "add", "-A")
    git(fixture, "commit", "-m", "v0.2.0 fixture")

    manifest = fixture / "data/manifest.yml"
    populated = manifest.read_text(encoding="utf-8").replace(
        "sources: []",
        "sources:\n  - id: local:curated.md\n    path: data/extracted/curated.md",
    )
    manifest.write_text(populated, encoding="utf-8")
    parsed_populated = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    curated = fixture / "data/extracted/curated.md"
    curated.write_text("# Curated Evidence\n\nBaseline observation.\n", encoding="utf-8")
    (fixture / "analysis/outputs/draft-findings.md").write_text(
        "user findings\n", encoding="utf-8"
    )
    (fixture / "data/raw/evidence.pdf").write_bytes(b"%PDF-1.4 user raw")

    git(fixture, "add", "-A")
    git(fixture, "commit", "-m", "user-populated v0.2.0 state")

    run_update(fixture, vcs_ref="v0.3.0", defaults=True, unsafe=False, overwrite=True)

    assert yaml.safe_load(manifest.read_text(encoding="utf-8")) == parsed_populated
    assert curated.read_text(encoding="utf-8") == "# Curated Evidence\n\nBaseline observation.\n"
    assert (fixture / "analysis/outputs/draft-findings.md").read_text(
        encoding="utf-8"
    ) == "user findings\n"
    assert (fixture / "data/raw/evidence.pdf").read_bytes() == b"%PDF-1.4 user raw"

    assert (fixture / "src/rehearsal_analysis/corpus_local.py").is_file()
    justfile = (fixture / "justfile").read_text(encoding="utf-8")
    assert "sync-manifest" in justfile and "build-corpus" in justfile

    _assert_clean_update(fixture)

    answers = yaml.safe_load(
        (fixture / ".copier-answers.yml").read_text(encoding="utf-8")
    )
    assert answers["project_name"] == "Rehearsal Analysis"


RENDERED_SMOKE = pytest.mark.skipif(
    os.environ.get("RENDERED_SMOKE") != "1",
    reason="set RENDERED_SMOKE=1 to uv-sync and check a rendered project",
)


@RENDERED_SMOKE
def test_rendered_project_tests_lint_notes_and_latex(tmp_path: Path) -> None:
    destination = render(
        tmp_path,
        {
            **ANSWERS,
            "project_name": "Audit & Risk_50%",
            "project_slug": "audit_risk_50",
            "organization_name": "Org #1 $EC",
            "author_name": "Analyst \\ Example",
        },
        "smoke",
    )
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT"}
    }
    outputs: dict[tuple[str, ...], str] = {}
    for argv in (
        ["uv", "run", "--python", "3.12", "pytest", "-q"],
        ["uv", "run", "--python", "3.12", "ruff", "check", "."],
        ["uv", "run", "--python", "3.12", "corpus", "info"],
        ["uv", "run", "--python", "3.12", "render-notes"],
    ):
        proc = subprocess.run(
            argv,
            cwd=destination,
            env=env,
            capture_output=True,
            text=True,
            timeout=900,
        )
        assert proc.returncode == 0, (
            f"{argv} failed in {destination}\n"
            f"stdout:\n{proc.stdout[-3000:]}\nstderr:\n{proc.stderr[-3000:]}"
        )
        outputs[tuple(argv)] = proc.stdout
    assert "corpus_mode: local" in outputs[("uv", "run", "--python", "3.12", "corpus", "info")]
    assert (destination / "docs/build/index.html").is_file()

    if shutil.which("latexmk"):
        proc = subprocess.run(
            [
                "latexmk",
                "-cd",
                "-pdf",
                "-halt-on-error",
                "-interaction=nonstopmode",
                "-outdir=build",
                "reports/main.tex",
            ],
            cwd=destination,
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert proc.returncode == 0, (
            f"latexmk failed:\nstdout:\n{proc.stdout[-3000:]}\nstderr:\n{proc.stderr[-3000:]}"
        )
        assert (destination / "reports/build/main.pdf").is_file()
