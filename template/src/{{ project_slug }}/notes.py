"""Render Markdown drafts and working notes into standalone HTML pages."""

from __future__ import annotations

import argparse
import html
from pathlib import Path

import markdown
import yaml

NOTE_SOURCE_DIRS = ("drafts", "notes")

_CSS = """
:root {
  --bg: #ffffff;
  --fg: #1b1f23;
  --muted: #57606a;
  --border: #d0d7de;
  --accent: #0969da;
  --surface: #f6f8fa;
  --banner-bg: #fff8c5;
  --banner-border: #d4a72c;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  line-height: 1.6;
  color: var(--fg);
  background: var(--bg);
}
header.banner {
  background: var(--banner-bg);
  border-bottom: 1px solid var(--banner-border);
  padding: 0.5rem 1.5rem;
  font-size: 0.85rem;
  font-weight: 600;
  display: flex;
  justify-content: space-between;
  gap: 1rem;
  flex-wrap: wrap;
}
main {
  max-width: 56rem;
  margin: 2rem auto;
  padding: 0 1.5rem 3rem;
}
h1, h2, h3, h4 { line-height: 1.25; margin-top: 1.6em; }
a { color: var(--accent); }
pre {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 0.9rem 1rem;
  overflow-x: auto;
}
code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.9em;
}
:not(pre) > code {
  background: var(--surface);
  padding: 0.15em 0.35em;
  border-radius: 4px;
}
table {
  width: 100%;
  border-collapse: collapse;
  margin: 1.2rem 0;
}
th, td {
  border: 1px solid var(--border);
  padding: 0.5rem 0.7rem;
  text-align: left;
}
th { background: var(--surface); }
blockquote {
  margin: 1rem 0;
  padding: 0.2rem 1rem;
  border-left: 4px solid var(--border);
  color: var(--muted);
}
.meta { color: var(--muted); font-size: 0.9rem; }
"""


def _load_project_meta(root: Path) -> tuple[str, str]:
    context_file = root / ".agents" / "context" / "project.yml"
    if not context_file.is_file():
        return "Architecture Analysis", "INTERNAL"
    try:
        loaded = yaml.safe_load(context_file.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError:
        return "Architecture Analysis", "INTERNAL"
    if not isinstance(loaded, dict):
        return "Architecture Analysis", "INTERNAL"
    name = str(loaded.get("project_name") or "Architecture Analysis")
    classification = str(loaded.get("classification") or "internal").upper()
    return name, classification


def _wrap_html(
    *,
    title: str,
    body_html: str,
    project_name: str,
    classification: str,
    back_href: str | None = None,
) -> str:
    nav = (
        f'<p class="meta"><a href="{html.escape(back_href, quote=True)}">'
        "All notes &amp; drafts</a></p>"
        if back_href
        else ""
    )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '  <meta charset="utf-8">\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"  <title>{html.escape(title)} — {html.escape(project_name)}</title>\n"
        f"  <style>{_CSS}</style>\n"
        "</head>\n"
        "<body>\n"
        '  <header class="banner">\n'
        f"    <span>{html.escape(project_name)}</span>\n"
        f"    <span>CLASSIFICATION: {html.escape(classification)}</span>\n"
        "  </header>\n"
        "  <main>\n"
        f"    {nav}\n"
        f"    {body_html}\n"
        "  </main>\n"
        "</body>\n"
        "</html>\n"
    )


def _extract_title(md_text: str, fallback: str) -> str:
    for line in md_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip() or fallback
    return fallback


def render_notes(root: Path, output_dir: Path | None = None) -> list[Path]:
    """Render ``docs/drafts/**/*.md`` and ``docs/notes/**/*.md`` to standalone HTML."""
    docs_dir = root / "docs"
    target_dir = output_dir or (docs_dir / "build")
    target_dir.mkdir(parents=True, exist_ok=True)
    project_name, classification = _load_project_meta(root)

    md = markdown.Markdown(
        extensions=["tables", "fenced_code", "toc", "sane_lists"]
    )
    rendered: list[Path] = []
    index_entries: list[tuple[str, str, str]] = []

    for sub in NOTE_SOURCE_DIRS:
        source_root = docs_dir / sub
        if not source_root.is_dir():
            continue
        for md_path in sorted(source_root.rglob("*.md")):
            rel = md_path.relative_to(docs_dir).with_suffix(".html")
            out_path = target_dir / rel
            out_path.parent.mkdir(parents=True, exist_ok=True)

            text = md_path.read_text(encoding="utf-8")
            title = _extract_title(text, md_path.stem)
            md.reset()
            body_html = md.convert(text)
            depth = len(rel.parts) - 1
            back_href = ("../" * depth) + "index.html"
            out_path.write_text(
                _wrap_html(
                    title=title,
                    body_html=body_html,
                    project_name=project_name,
                    classification=classification,
                    back_href=back_href,
                ),
                encoding="utf-8",
            )
            rendered.append(out_path)
            index_entries.append((sub, rel.as_posix(), title))

    items_html = "\n".join(
        f'<li><code>{html.escape(kind)}</code>: '
        f'<a href="{html.escape(href, quote=True)}">{html.escape(title)}</a> '
        f'<span class="meta">({html.escape(href)})</span></li>'
        for kind, href, title in index_entries
    )
    listing = (
        f"<ul>\n{items_html}\n</ul>"
        if index_entries
        else "<p>No Markdown drafts or notes found.</p>"
    )
    index_body = (
        f"<h1>{html.escape(project_name)} — Notes &amp; Drafts</h1>\n" + listing
    )
    index_path = target_dir / "index.html"
    index_path.write_text(
        _wrap_html(
            title="Notes & Drafts Index",
            body_html=index_body,
            project_name=project_name,
            classification=classification,
        ),
        encoding="utf-8",
    )
    rendered.append(index_path)
    return rendered


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="render-notes",
        description="Render docs/drafts and docs/notes Markdown files to standalone HTML.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Project root directory (defaults to current working directory).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output HTML directory (defaults to docs/build).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = (args.root or Path.cwd()).resolve()
    out = args.output
    if out is not None and not out.is_absolute():
        out = root / out
    written = render_notes(root, output_dir=out)
    print(f"rendered {len(written)} HTML file(s) to {(out or root / 'docs/build')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
