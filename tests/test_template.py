import tomllib
from pathlib import Path

import pytest
from copier import run_copy


ANSWERS = {
    "project_name": "System Performance Review",
    "project_slug": "system_performance_review",
    "project_description": 'Performance and architecture "evidence" review',
    "author_name": 'Test "Analyst"',
    "organization_name": "Test Architecture Office",
    "confidentiality": "internal",
    "python_version": "3.12",
}


def test_template_renders_a_working_project(tmp_path: Path) -> None:
    destination = tmp_path / "rendered"
    run_copy(".", destination, data=ANSWERS, defaults=True, unsafe=False)

    pyproject = tomllib.loads((destination / "pyproject.toml").read_text(encoding="utf-8"))

    assert pyproject["project"]["name"] == "system-performance-review"
    assert pyproject["project"]["authors"][0]["name"] == 'Test "Analyst"'
    assert (destination / "src/system_performance_review/__init__.py").is_file()
    assert (destination / ".agents/skills/analyze-evidence/SKILL.md").is_file()
    assert (destination / "data/raw/.gitkeep").is_file()
    assert (destination / "reports/main.tex").is_file()
    assert "System Performance Review" in (destination / "README.md").read_text(encoding="utf-8")


def test_template_rejects_python_keywords_as_slugs(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="not a keyword"):
        run_copy(
            ".",
            tmp_path / "invalid",
            data={**ANSWERS, "project_slug": "class"},
            defaults=True,
            unsafe=False,
        )
