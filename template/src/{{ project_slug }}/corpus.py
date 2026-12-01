"""Read-only consumer for local Markdown/plain-text corpora and v2 evidence releases."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Literal

import polars as pl
from pydantic import BaseModel, ConfigDict, ValidationError

from .corpus_local import (
    LOCAL_PRODUCER,
    build_local_release,
    has_local_corpus_content,
    load_local_corpus_data,
    parse_sections,
    resolve_local_file,
    sync_local_manifest,
)

EXPECTED_SCHEMA_VERSION = 2
ENV_CORPUS_DIR = "ARCHON_CORPUS_DIR"
DEFAULT_CORPUS_REL = Path("data/corpus")

_LATEX_ESCAPES = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "$": r"\$",
    "&": r"\&",
    "%": r"\%",
    "#": r"\#",
    "_": r"\_",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}

__all__ = [
    "LOCAL_PRODUCER",
    "Corpus",
    "CorpusError",
    "CatalogEntry",
    "ReleaseMetadata",
    "SectionRecord",
    "TextSlice",
    "build_corpus",
    "format_citation",
    "latex_escape",
    "open_corpus",
    "parse_sections",
    "resolve_corpus_dir",
    "sync_manifest",
]


class CorpusError(RuntimeError):
    """Error raised when reading, validating, or building an evidence corpus."""


class ReleaseMetadata(BaseModel):
    """Top-level ``release.json`` contract (shared by v2 releases and local corpora)."""

    model_config = ConfigDict(frozen=True)

    schema_version: int
    release_digest: str
    built_at: str
    document_count: int
    vision_enabled: bool
    sources: list[str]
    producer: str | None = None


class CatalogEntry(BaseModel):
    """One document entry in ``indices/catalog.json`` or derived from ``manifest.yml``."""

    model_config = ConfigDict(frozen=True)

    id: str
    path: str
    title: str
    source: str
    date: str
    preview: str
    token_estimate: int
    vision_extracted: bool
    revision: str
    sha256: str
    markdown_sha256: str


class SectionRecord(BaseModel):
    """One 1-based inclusive locator or heading span."""

    model_config = ConfigDict(frozen=True)

    document_id: str
    file: str
    kind: str
    label: str
    unit: int | None = None
    start_line: int
    end_line: int


class TextSlice(BaseModel):
    """Exact 1-based inclusive text slice with formatted citation."""

    model_config = ConfigDict(frozen=True)

    document_id: str
    file: str
    start_line: int
    end_line: int
    total_lines: int
    locator: str
    citation: str
    text: str


def latex_escape(value: str) -> str:
    """Escape plain text for safe LaTeX interpolation."""
    return "".join(_LATEX_ESCAPES.get(ch, ch) for ch in str(value))


def format_citation(
    doc_id: str,
    locator: str,
    *,
    style: Literal["text", "markdown", "latex"] = "text",
) -> str:
    """Format a traceable citation for text, Markdown, or LaTeX output."""
    if style in {"text", "markdown"}:
        return f"[{doc_id} | {locator}]"
    if style == "latex":
        return f"\\citeevidence{{{latex_escape(doc_id)}}}{{{latex_escape(locator)}}}"
    raise CorpusError(f"unsupported citation style: {style!r}")


def read_dotenv_var(env_path: Path, key: str) -> str | None:
    """Read a single non-empty variable from a ``.env`` file if present."""
    if not env_path.is_file():
        return None
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        if "=" not in line:
            continue
        name, value = line.split("=", 1)
        if name.strip() != key:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].strip()
        return value or None
    return None


def resolve_corpus_dir(
    corpus_dir: Path | None = None,
    *,
    project_root: Path | None = None,
) -> Path:
    """Resolve the configured corpus release directory.

    Precedence:
    1. Explicit ``corpus_dir`` argument.
    2. ``ARCHON_CORPUS_DIR`` environment variable.
    3. ``ARCHON_CORPUS_DIR`` from ``<project_root>/.env``.
    4. ``<project_root>/data/corpus``.
    """
    base = (project_root or Path.cwd()).resolve()
    if corpus_dir is not None:
        return corpus_dir if corpus_dir.is_absolute() else (base / corpus_dir)
    raw = os.environ.get(ENV_CORPUS_DIR) or read_dotenv_var(base / ".env", ENV_CORPUS_DIR)
    if raw:
        candidate = Path(raw)
        return candidate if candidate.is_absolute() else (base / candidate)
    return base / DEFAULT_CORPUS_REL


class Corpus:
    """Read-only interface to a v2 evidence release or local Markdown/plain-text corpus."""

    def __init__(
        self,
        root: Path,
        metadata: ReleaseMetadata,
        catalog_entries: list[CatalogEntry],
        sections_path: Path | None = None,
        *,
        mode: Literal["release", "local"] = "release",
        section_records: list[SectionRecord] | None = None,
    ) -> None:
        self.root = root
        self.mode = mode
        self.metadata = metadata
        self._catalog = catalog_entries
        self._by_id = {entry.id: entry for entry in catalog_entries}
        self._sections_path = sections_path
        self._section_records = section_records

    @classmethod
    def _open_release(cls, root: Path) -> Corpus:
        release_file = root / "release.json"
        if not release_file.is_file():
            raise CorpusError(
                f"missing release.json in {root}; expected a schema_version="
                f"{EXPECTED_SCHEMA_VERSION} v2 evidence release."
            )
        try:
            raw_meta = json.loads(release_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise CorpusError(f"invalid JSON in {release_file}: {exc}") from exc
        if not isinstance(raw_meta, dict):
            raise CorpusError(f"invalid release.json in {root}: expected JSON object")
        schema_version = raw_meta.get("schema_version")
        if schema_version != EXPECTED_SCHEMA_VERSION:
            raise CorpusError(
                f"unsupported corpus schema_version={schema_version!r} in {release_file}; "
                f"expected {EXPECTED_SCHEMA_VERSION}"
            )
        try:
            metadata = ReleaseMetadata.model_validate(raw_meta)
        except ValidationError as exc:
            raise CorpusError(f"invalid release.json metadata in {release_file}: {exc}") from exc

        catalog_file = root / "indices" / "catalog.json"
        sections_file = root / "indices" / "sections.parquet"
        extracted_dir = root / "extracted"
        for required, kind in (
            (catalog_file, "file"),
            (sections_file, "file"),
            (extracted_dir, "dir"),
        ):
            ok = required.is_file() if kind == "file" else required.is_dir()
            if not ok:
                raise CorpusError(f"incomplete v2 release in {root}: missing {required}")

        try:
            raw_catalog = json.loads(catalog_file.read_text(encoding="utf-8"))
            if not isinstance(raw_catalog, list):
                raise CorpusError(f"invalid catalog.json in {root}: expected JSON list")
            catalog_entries = [CatalogEntry.model_validate(item) for item in raw_catalog]
        except (json.JSONDecodeError, ValidationError) as exc:
            raise CorpusError(f"invalid catalog.json in {catalog_file}: {exc}") from exc

        return cls(
            root=root,
            metadata=metadata,
            catalog_entries=catalog_entries,
            sections_path=sections_file,
            mode="release",
        )

    @classmethod
    def _open_local(cls, root: Path) -> Corpus:
        resolved = root.resolve()
        raw_meta, raw_catalog, raw_sections = load_local_corpus_data(
            resolved,
            schema_version=EXPECTED_SCHEMA_VERSION,
            error_cls=CorpusError,
        )
        try:
            metadata = ReleaseMetadata.model_validate(raw_meta)
            catalog_entries = [CatalogEntry.model_validate(item) for item in raw_catalog]
            section_records = [SectionRecord.model_validate(row) for row in raw_sections]
        except ValidationError as exc:
            raise CorpusError(f"invalid local corpus metadata in {resolved}: {exc}") from exc

        return cls(
            root=resolved,
            metadata=metadata,
            catalog_entries=catalog_entries,
            sections_path=None,
            mode="local",
            section_records=section_records,
        )

    @classmethod
    def open(
        cls,
        corpus_dir: Path | None = None,
        *,
        project_root: Path | None = None,
        mode: Literal["auto", "release", "local"] = "auto",
    ) -> Corpus:
        """Open a validated v2 evidence release or local Markdown/plain-text corpus."""
        if mode not in {"auto", "release", "local"}:
            raise CorpusError(f"unsupported corpus mode: {mode!r}")

        base = (project_root or Path.cwd()).resolve()
        env_override = os.environ.get(ENV_CORPUS_DIR) or read_dotenv_var(
            base / ".env", ENV_CORPUS_DIR
        )
        explicitly_configured = corpus_dir is not None or bool(env_override)

        if explicitly_configured:
            configured = resolve_corpus_dir(corpus_dir, project_root=base)
            if not configured.is_dir():
                raise CorpusError(
                    f"corpus directory not found at {configured}. "
                    f"Point {ENV_CORPUS_DIR} or --corpus-dir to a v2 release or a local "
                    "manifest/Markdown directory."
                )
            resolved = configured.resolve()
            if mode == "release" or (mode == "auto" and (resolved / "release.json").is_file()):
                return cls._open_release(resolved)
            if mode == "local" or has_local_corpus_content(resolved):
                return cls._open_local(resolved)
            raise CorpusError(
                f"missing release.json in {resolved}; expected a schema_version="
                f"{EXPECTED_SCHEMA_VERSION} v2 evidence release or a local corpus "
                "(manifest.yml or Markdown/plain-text documents)."
            )

        if mode == "local":
            local_dir = base / "data"
            if not local_dir.is_dir():
                raise CorpusError(f"local corpus directory not found at {local_dir}.")
            return cls._open_local(local_dir)

        default_corpus = base / DEFAULT_CORPUS_REL
        if mode == "release":
            if not default_corpus.is_dir():
                raise CorpusError(
                    f"corpus directory not found at {default_corpus}. "
                    f"Expose a v2 release at {DEFAULT_CORPUS_REL}/ or set {ENV_CORPUS_DIR} "
                    "in .env (see .env.example)."
                )
            return cls._open_release(default_corpus.resolve())

        if default_corpus.is_dir():
            resolved = default_corpus.resolve()
            if (resolved / "release.json").is_file():
                return cls._open_release(resolved)
            if has_local_corpus_content(resolved):
                return cls._open_local(resolved)
            raise CorpusError(
                f"missing release.json in {resolved}; expected a v2 evidence release or "
                f"local documents, or remove empty {DEFAULT_CORPUS_REL}/ to use data/manifest.yml."
            )

        local_dir = base / "data"
        if local_dir.is_dir():
            return cls._open_local(local_dir)

        raise CorpusError(
            f"corpus directory not found at {default_corpus} or {local_dir}. "
            f"Curate local Markdown/text documents in data/manifest.yml and data/extracted/, "
            f"expose a v2 release at {DEFAULT_CORPUS_REL}/, or set {ENV_CORPUS_DIR} in .env."
        )

    def _resolve_extracted(self, rel_path: str) -> Path:
        if self.mode == "local":
            target, _ = resolve_local_file(self.root, rel_path, error_cls=CorpusError)
            return target

        if not rel_path or Path(rel_path).is_absolute():
            raise CorpusError(f"unsafe document path in catalog: {rel_path!r}")
        if ".." in Path(rel_path).parts:
            raise CorpusError(f"unsafe document path in catalog: {rel_path!r}")
        extracted_root = (self.root / "extracted").resolve()
        target = (self.root / rel_path).resolve()
        if target == extracted_root or not target.is_relative_to(extracted_root):
            raise CorpusError(f"document path escapes extracted/: {rel_path!r}")
        if not target.is_file():
            raise CorpusError(f"missing extracted Markdown file: {rel_path}")
        return target

    def get_document(self, doc_id: str) -> CatalogEntry:
        """Return catalog metadata for ``doc_id`` or raise :class:`CorpusError`."""
        entry = self._by_id.get(doc_id)
        if entry is None:
            raise CorpusError(f"unknown document id: {doc_id!r}")
        return entry

    def catalog(
        self,
        *,
        source: str | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[CatalogEntry]:
        """Filter and page catalog entries."""
        if limit < 0 or offset < 0:
            raise CorpusError("limit and offset must be non-negative")
        needle = query.casefold() if query else None
        results: list[CatalogEntry] = []
        for entry in self._catalog:
            if source is not None and entry.source != source:
                continue
            if needle is not None:
                haystack = " ".join(
                    [entry.id, entry.title, entry.path, entry.preview, entry.source]
                ).casefold()
                if needle not in haystack:
                    continue
            results.append(entry)
        return results[offset : offset + limit]

    def sections(
        self,
        *,
        doc_id: str | None = None,
        kind: str | None = None,
        unit: int | None = None,
        query: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[SectionRecord]:
        """Query 1-based inclusive section/locator rows."""
        if limit < 0 or offset < 0:
            raise CorpusError("limit and offset must be non-negative")
        if self._sections_path is None:
            needle = query.lower() if query is not None else None
            rows = [
                row
                for row in (self._section_records or [])
                if (doc_id is None or row.document_id == doc_id)
                and (kind is None or row.kind == kind)
                and (unit is None or row.unit == unit)
                and (needle is None or needle in row.label.lower())
            ]
            return rows[offset : offset + limit]

        frame = pl.read_parquet(self._sections_path)
        if doc_id is not None:
            frame = frame.filter(pl.col("document_id") == doc_id)
        if kind is not None:
            frame = frame.filter(pl.col("kind") == kind)
        if unit is not None:
            frame = frame.filter(pl.col("unit") == unit)
        if query is not None:
            frame = frame.filter(
                pl.col("label").str.to_lowercase().str.contains(query.lower(), literal=True)
            )
        sliced = frame.slice(offset, limit)
        return [SectionRecord.model_validate(row) for row in sliced.iter_rows(named=True)]

    def slice_lines(
        self,
        doc_id: str,
        start_line: int,
        end_line: int,
        *,
        locator: str | None = None,
        style: Literal["text", "markdown", "latex"] = "text",
    ) -> TextSlice:
        """Read an exact 1-based inclusive line range from a corpus document."""
        doc = self.get_document(doc_id)
        path = self._resolve_extracted(doc.path)
        lines = path.read_text(encoding="utf-8").splitlines()
        total_lines = len(lines)
        if total_lines == 0:
            raise CorpusError(f"document {doc_id!r} is empty")
        if start_line < 1 or end_line < start_line or end_line > total_lines:
            raise CorpusError(
                f"invalid line range {start_line}..{end_line} for {doc_id!r} "
                f"(valid range: 1..{total_lines})"
            )
        effective_locator = locator or f"lines {start_line}-{end_line}"
        text = "\n".join(lines[start_line - 1 : end_line])
        return TextSlice(
            document_id=doc_id,
            file=doc.path,
            start_line=start_line,
            end_line=end_line,
            total_lines=total_lines,
            locator=effective_locator,
            citation=format_citation(doc_id, effective_locator, style=style),
            text=text,
        )

    def slice_section(
        self,
        doc_id: str,
        *,
        kind: str | None = None,
        unit: int | None = None,
        label: str | None = None,
        style: Literal["text", "markdown", "latex"] = "text",
    ) -> TextSlice:
        """Slice the unique section matching ``kind`` / ``unit`` / ``label``."""
        self.get_document(doc_id)
        matches = self.sections(doc_id=doc_id, kind=kind, unit=unit, limit=10_000)
        if label is not None:
            exact = [item for item in matches if item.label.casefold() == label.casefold()]
            matches = exact or [
                item for item in matches if label.casefold() in item.label.casefold()
            ]
        if not matches:
            raise CorpusError(
                f"no matching section in {doc_id!r} (kind={kind!r}, unit={unit!r}, label={label!r})"
            )
        if len(matches) > 1:
            preview = ", ".join(
                f"{item.kind}:{item.label} ({item.start_line}-{item.end_line})"
                for item in matches[:5]
            )
            raise CorpusError(
                f"multiple sections matched in {doc_id!r}; disambiguate among: {preview}"
            )
        section = matches[0]
        locator = f"{section.label} (lines {section.start_line}-{section.end_line})"
        return self.slice_lines(
            doc_id,
            section.start_line,
            section.end_line,
            locator=locator,
            style=style,
        )

    def render_evidence_register_latex(self) -> str:
        """Render a LaTeX Evidence Register snippet citing ``release_digest``."""
        meta = self.metadata
        sources_text = ", ".join(meta.sources) if meta.sources else "none"
        if self.mode == "local":
            origin = "local corpus"
        elif meta.producer:
            origin = f"v2 release ({meta.producer})"
        else:
            origin = "v2 release"
        lines = [
            f"% Generated by `corpus export-register` from {origin}",
            (
                f"Corpus ({latex_escape(origin)}) digest: "
                f"\\texttt{{{latex_escape(meta.release_digest)}}}"
            ),
            (
                f"(schema v{meta.schema_version}, built \\texttt{{{latex_escape(meta.built_at)}}}, "
                f"{meta.document_count} document(s), vision enabled: "
                f"{'true' if meta.vision_enabled else 'false'}, "
                f"sources: \\texttt{{{latex_escape(sources_text)}}})."
            ),
            "",
        ]
        if not self._catalog:
            lines.append("No documents are present in this corpus.")
            return "\n".join(lines) + "\n"

        lines.extend(
            [
                r"\begin{longtable}{@{}llllr@{}}",
                r"\toprule",
                r"\textbf{Document ID} & \textbf{Title} & \textbf{Source} "
                r"& \textbf{Revision} & \textbf{Tokens} \\",
                r"\midrule",
                r"\endhead",
            ]
        )
        for entry in self._catalog:
            lines.append(
                f"\\texttt{{{latex_escape(entry.id)}}} & "
                f"{latex_escape(entry.title)} & "
                f"{latex_escape(entry.source)} & "
                f"\\texttt{{{latex_escape(entry.revision)}}} & "
                f"{entry.token_estimate} \\\\"
            )
        lines.extend(
            [
                r"\bottomrule",
                r"\end{longtable}",
            ]
        )
        return "\n".join(lines) + "\n"


def open_corpus(
    corpus_dir: Path | None = None,
    *,
    project_root: Path | None = None,
    mode: Literal["auto", "release", "local"] = "auto",
) -> Corpus:
    """Convenience wrapper around :meth:`Corpus.open`."""
    return Corpus.open(corpus_dir, project_root=project_root, mode=mode)


def build_corpus(
    source_dir: Path | None = None,
    output_dir: Path | None = None,
    *,
    project_root: Path | None = None,
    force: bool = False,
) -> dict:
    """Build a standalone v2 evidence release from a local manifest or text folder."""
    base = (project_root or Path.cwd()).resolve()
    src = (
        (source_dir if source_dir.is_absolute() else (base / source_dir))
        if source_dir is not None
        else (base / "data")
    )
    out = (
        (output_dir if output_dir.is_absolute() else (base / output_dir))
        if output_dir is not None
        else (base / "data" / "processed" / "corpus")
    )
    return build_local_release(
        src,
        out,
        schema_version=EXPECTED_SCHEMA_VERSION,
        force=force,
        error_cls=CorpusError,
    )


def sync_manifest(
    manifest_path: Path | None = None,
    scan_dir: Path | None = None,
    *,
    project_root: Path | None = None,
    source: str = "local",
    refresh: bool = False,
    prune: bool = False,
    dry_run: bool = False,
) -> dict:
    """Discover local Markdown/plain-text documents and sync ``data/manifest.yml``."""
    base = (project_root or Path.cwd()).resolve()
    manifest = (
        (manifest_path if manifest_path.is_absolute() else (base / manifest_path))
        if manifest_path is not None
        else (base / "data" / "manifest.yml")
    )
    scan = (
        (scan_dir if scan_dir.is_absolute() else (base / scan_dir))
        if scan_dir is not None
        else (base / "data" / "extracted")
    )
    return sync_local_manifest(
        manifest,
        scan,
        project_root=base,
        source=source,
        refresh=refresh,
        prune=prune,
        dry_run=dry_run,
        error_cls=CorpusError,
    )


def _parse_lines_arg(spec: str) -> tuple[int, int]:
    if ":" not in spec:
        raise CorpusError(f"expected START:END for --lines, got {spec!r}")
    start_raw, end_raw = spec.split(":", 1)
    try:
        start, end = int(start_raw), int(end_raw)
    except ValueError as exc:
        raise CorpusError(f"invalid integer line bounds in {spec!r}") from exc
    return start, end


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="corpus",
        description=(
            "Query, slice, and build evidence corpora from local Markdown/plain-text "
            "documents or immutable v2 releases."
        ),
    )
    parser.add_argument(
        "--corpus-dir",
        type=Path,
        default=None,
        help="Override corpus directory (defaults to ARCHON_CORPUS_DIR, data/corpus/, or data/).",
    )
    parser.add_argument(
        "--mode",
        choices=["auto", "release", "local"],
        default="auto",
        help="Corpus resolution mode (default auto).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    info_p = sub.add_parser("info", help="Show active corpus metadata.")
    info_p.add_argument("--json", action="store_true", help="Output JSON.")

    cat_p = sub.add_parser("catalog", help="List and filter corpus documents.")
    cat_p.add_argument("--source", help="Filter by source alias.")
    cat_p.add_argument("--query", help="Case-insensitive substring filter.")
    cat_p.add_argument("--limit", type=int, default=50, help="Maximum rows (default 50).")
    cat_p.add_argument("--offset", type=int, default=0, help="Row offset (default 0).")
    cat_p.add_argument("--json", action="store_true", help="Output JSON.")

    sec_p = sub.add_parser("sections", help="Query locator/heading rows.")
    sec_p.add_argument("--doc", dest="doc_id", help="Filter by document ID.")
    sec_p.add_argument("--kind", help="Filter by kind (page, slide, sheet, heading).")
    sec_p.add_argument("--unit", type=int, help="Filter by numeric unit / heading level.")
    sec_p.add_argument("--query", help="Case-insensitive label substring filter.")
    sec_p.add_argument("--limit", type=int, default=100, help="Maximum rows (default 100).")
    sec_p.add_argument("--offset", type=int, default=0, help="Row offset (default 0).")
    sec_p.add_argument("--json", action="store_true", help="Output JSON.")

    slice_p = sub.add_parser("slice", help="Read an exact 1-based line range or section.")
    slice_p.add_argument("doc_id", help="Document ID from the active catalog.")
    target = slice_p.add_mutually_exclusive_group(required=True)
    target.add_argument("--lines", help="1-based inclusive range START:END.")
    target.add_argument("--page", type=int, help="Page number.")
    target.add_argument("--slide", type=int, help="Slide number.")
    target.add_argument("--sheet", help="Spreadsheet sheet name.")
    target.add_argument("--heading", help="Heading text.")
    slice_p.add_argument(
        "--format",
        choices=["text", "latex", "json"],
        default="text",
        help="Output format (default text).",
    )

    cite_p = sub.add_parser("cite", help="Format a citation string for a document locator.")
    cite_p.add_argument("doc_id", help="Document ID.")
    cite_p.add_argument("locator", help="Locator string (e.g. 'page 3').")
    cite_p.add_argument("--latex", action="store_true", help="Emit \\citeevidence{...}{...}.")

    reg_p = sub.add_parser(
        "export-register",
        help="Render LaTeX Evidence Register citing release_digest and catalog entries.",
    )
    reg_p.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional output path (defaults to stdout).",
    )

    build_p = sub.add_parser(
        "build",
        help="Materialize local manifest/Markdown documents into a v2 release directory.",
    )
    build_p.add_argument(
        "--source-dir",
        type=Path,
        default=None,
        help="Local corpus root containing manifest.yml or text files (default data/).",
    )
    build_p.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Target v2 release directory (default data/processed/corpus).",
    )
    build_p.add_argument(
        "--force",
        action="store_true",
        help="Overwrite a non-empty non-release directory (never overwrites external releases).",
    )
    build_p.add_argument("--json", action="store_true", help="Output JSON.")

    sync_p = sub.add_parser(
        "sync-manifest",
        help="Discover local Markdown/plain-text files and synchronize data/manifest.yml.",
    )
    sync_p.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help="Manifest path to update (default data/manifest.yml).",
    )
    sync_p.add_argument(
        "--scan-dir",
        type=Path,
        default=None,
        help="Directory to scan for .md/.markdown/.txt files (default data/extracted).",
    )
    sync_p.add_argument(
        "--source",
        default="local",
        help="Source alias assigned to newly discovered entries (default local).",
    )
    sync_p.add_argument(
        "--refresh",
        action="store_true",
        help="Update checksums and timestamps for modified existing text entries.",
    )
    sync_p.add_argument(
        "--prune",
        action="store_true",
        help="Remove manifest entries whose target files no longer exist.",
    )
    sync_p.add_argument(
        "--dry-run",
        action="store_true",
        help="Report pending changes without writing the manifest.",
    )
    sync_p.add_argument("--json", action="store_true", help="Output JSON.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "cite":
            style: Literal["text", "latex"] = "latex" if args.latex else "text"
            print(format_citation(args.doc_id, args.locator, style=style))
            return 0

        if args.command == "build":
            result = build_corpus(
                args.source_dir or args.corpus_dir,
                args.output,
                force=args.force,
            )
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print(f"built v2 release at {result['output']}")
                print(f"release_digest: {result['release_digest']}")
                print(f"document_count: {result['document_count']}")
            return 0

        if args.command == "sync-manifest":
            result = sync_manifest(
                args.manifest,
                args.scan_dir,
                source=args.source,
                refresh=args.refresh,
                prune=args.prune,
                dry_run=args.dry_run,
            )
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                suffix = " (dry-run)" if result["dry_run"] else ""
                print(
                    f"manifest: {result['manifest']}{suffix} "
                    f"(added={result['added']}, updated={result['updated']}, "
                    f"pruned={result['pruned']}, unchanged={result['unchanged']}, "
                    f"total={result['total']})"
                )
                if result["missing"]:
                    print(f"missing: {', '.join(result['missing'])}")
            return 0

        corpus = open_corpus(args.corpus_dir, mode=args.mode)
        if args.command == "info":
            meta = corpus.metadata
            if args.json:
                payload = {
                    "corpus_mode": corpus.mode,
                    "corpus_root": str(corpus.root),
                    **meta.model_dump(),
                }
                print(json.dumps(payload, indent=2))
            else:
                print(f"corpus_mode: {corpus.mode}")
                print(f"corpus_root: {corpus.root}")
                print(f"schema_version: {meta.schema_version}")
                if meta.producer:
                    print(f"producer: {meta.producer}")
                print(f"release_digest: {meta.release_digest}")
                print(f"built_at: {meta.built_at}")
                print(f"document_count: {meta.document_count}")
                print(f"vision_enabled: {meta.vision_enabled}")
                print(f"sources: {', '.join(meta.sources) if meta.sources else '(none)'}")
        elif args.command == "catalog":
            entries = corpus.catalog(
                source=args.source, query=args.query, limit=args.limit, offset=args.offset
            )
            if args.json:
                print(json.dumps([e.model_dump() for e in entries], indent=2))
            else:
                for entry in entries:
                    print(
                        f"{entry.id}\t{entry.source}\t~{entry.token_estimate}tok\t"
                        f"{entry.title}\t{entry.path}"
                    )
        elif args.command == "sections":
            rows = corpus.sections(
                doc_id=args.doc_id,
                kind=args.kind,
                unit=args.unit,
                query=args.query,
                limit=args.limit,
                offset=args.offset,
            )
            if args.json:
                print(json.dumps([r.model_dump() for r in rows], indent=2))
            else:
                for row in rows:
                    print(
                        f"{row.document_id}\t{row.kind}\t{row.label}\t"
                        f"{row.start_line}-{row.end_line}"
                    )
        elif args.command == "slice":
            style_arg: Literal["text", "latex"] = "latex" if args.format == "latex" else "text"
            if args.lines:
                start, end = _parse_lines_arg(args.lines)
                sliced = corpus.slice_lines(args.doc_id, start, end, style=style_arg)
            elif args.page is not None:
                sliced = corpus.slice_section(
                    args.doc_id, kind="page", unit=args.page, style=style_arg
                )
            elif args.slide is not None:
                sliced = corpus.slice_section(
                    args.doc_id, kind="slide", unit=args.slide, style=style_arg
                )
            elif args.sheet is not None:
                sliced = corpus.slice_section(
                    args.doc_id, kind="sheet", label=args.sheet, style=style_arg
                )
            else:
                sliced = corpus.slice_section(
                    args.doc_id, kind="heading", label=args.heading, style=style_arg
                )

            if args.format == "json":
                print(sliced.model_dump_json(indent=2))
            else:
                print(f"% {sliced.citation}" if args.format == "latex" else sliced.citation)
                print(sliced.text)
        elif args.command == "export-register":
            latex = corpus.render_evidence_register_latex()
            if args.output is not None:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(latex, encoding="utf-8")
                print(f"wrote {args.output}")
            else:
                print(latex, end="")
    except CorpusError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
