"""Local Markdown/plain-text corpus loader, manifest sync, and v2 release builder."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import yaml

SUPPORTED_TEXT_SUFFIXES = frozenset({".md", ".markdown", ".txt"})
LOCAL_PRODUCER = "archon-local"

SECTIONS_SCHEMA = {
    "document_id": pl.String,
    "file": pl.String,
    "kind": pl.String,
    "label": pl.String,
    "unit": pl.Int64,
    "start_line": pl.Int64,
    "end_line": pl.Int64,
}

_MARKER_PAGE = re.compile(r"^<!--\s*page:\s*(\d+)\s*-->\s*$")
_MARKER_SLIDE = re.compile(r"^<!--\s*Slide number:\s*(\d+)\s*-->\s*$")
_MARKER_SHEET = re.compile(
    r'^<!--\s*sheet:\s*"([^"]+)"\s*range:\s*[A-Z]+\d+:[A-Z]+\d+\s*-->\s*$'
)
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_FENCE = re.compile(r"^\s*(```+|~~~+)")
_LEADING_WIKILINK = re.compile(r"^\s*\[\[[^\]]+\]\]\s*$")
_SAFE_STEM = re.compile(r"[^A-Za-z0-9._-]+")


def utc_now() -> str:
    """Return current UTC timestamp in compact ISO-8601 format."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def mtime_iso(path: Path) -> str:
    """Return a file's modification timestamp in millisecond UTC ISO-8601 format."""
    dt = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def revision_token(path: Path) -> str:
    """Build a deterministic revision string from file mtime and byte size."""
    stat = path.stat()
    dt = datetime.fromtimestamp(stat.st_mtime, tz=UTC)
    ts = dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return f"{ts}:{stat.st_size}"


def sanitize_stem(name: str) -> str:
    """Sanitize a filename stem for safe cross-platform release filenames."""
    stem = Path(name).stem or "document"
    return _SAFE_STEM.sub("_", stem).strip("_") or "document"


def media_type_for(path: Path) -> str:
    """Return the IANA media type for a supported text document."""
    if path.suffix.lower() in {".md", ".markdown"}:
        return "text/markdown"
    return "text/plain"


def extract_title(text: str, fallback: str) -> str:
    """Extract the first Markdown heading before prose, skipping comments and wikilinks."""
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("<!--") or _LEADING_WIKILINK.match(line):
            continue
        if match := _HEADING.match(line):
            return match.group(2).strip()
        break
    return fallback


def extract_preview(text: str, limit: int = 240) -> str:
    """Collapse whitespace and return a bounded preview snippet."""
    return " ".join(text.split())[:limit]


def parse_sections(document_id: str, file_rel: str, text: str) -> list[dict]:
    """Parse locator comments and H1-H3 headings into 1-based inclusive line ranges.

    Page, slide, and sheet sections run until the next locator marker or EOF.
    Heading sections run until the next heading of equal or higher level, the
    next locator marker, or EOF — whichever comes first. Fenced code blocks
    (````` or ``~~~``) are tracked by opening fence character and length so
    headings inside code examples are ignored.
    """
    lines = text.splitlines()
    events: list[dict] = []
    fence_char: str | None = None
    fence_len = 0

    for number, line in enumerate(lines, start=1):
        if fence_match := _FENCE.match(line):
            marker = fence_match.group(1)
            remainder = line[fence_match.end() :]
            if fence_char is None:
                if not (marker[0] == "`" and "`" in remainder):
                    fence_char = marker[0]
                    fence_len = len(marker)
                    continue
            elif marker[0] == fence_char and len(marker) >= fence_len and not remainder.strip():
                fence_char = None
                fence_len = 0
                continue
        if fence_char is not None:
            continue

        if match := _MARKER_PAGE.match(line):
            events.append(
                {
                    "kind": "page",
                    "label": f"page {match.group(1)}",
                    "unit": int(match.group(1)),
                    "start_line": number,
                }
            )
        elif match := _MARKER_SLIDE.match(line):
            events.append(
                {
                    "kind": "slide",
                    "label": f"slide {match.group(1)}",
                    "unit": int(match.group(1)),
                    "start_line": number,
                }
            )
        elif match := _MARKER_SHEET.match(line):
            events.append(
                {
                    "kind": "sheet",
                    "label": match.group(1),
                    "unit": None,
                    "start_line": number,
                }
            )
        elif (match := _HEADING.match(line)) and len(match.group(1)) <= 3:
            events.append(
                {
                    "kind": "heading",
                    "label": match.group(2).strip(),
                    "unit": len(match.group(1)),
                    "start_line": number,
                }
            )

    rows: list[dict] = []
    for index, event in enumerate(events):
        boundary = len(lines)
        if event["kind"] == "heading":
            for later in events[index + 1 :]:
                if later["kind"] != "heading" or later["unit"] <= event["unit"]:
                    boundary = later["start_line"] - 1
                    break
        else:
            for later in events[index + 1 :]:
                if later["kind"] != "heading":
                    boundary = later["start_line"] - 1
                    break
        rows.append(
            {
                "document_id": document_id,
                "file": file_rel,
                "kind": event["kind"],
                "label": event["label"],
                "unit": event["unit"],
                "start_line": event["start_line"],
                "end_line": max(boundary, event["start_line"]),
            }
        )
    return rows


def compute_release_digest(
    schema_version: int,
    entries: list[tuple[str, str, str, str]],
) -> str:
    """Compute a deterministic SHA-256 digest over schema version and sorted entries."""
    digest = hashlib.sha256(f"schema:{schema_version}".encode())
    for doc_id, revision, markdown_sha256, path_or_name in sorted(entries):
        digest.update(
            "\x00".join([doc_id, revision, markdown_sha256, path_or_name]).encode("utf-8")
        )
        digest.update(b"\x00")
    return digest.hexdigest()


def release_filename(doc_id: str, rel_path: str, markdown_sha256: str) -> str:
    """Format an immutable release filename matching the v2 release layout."""
    doc_digest = hashlib.sha256(doc_id.encode("utf-8")).hexdigest()[:8]
    return f"{sanitize_stem(rel_path)}--{doc_digest}-{markdown_sha256[:12]}.md"


def discover_text_files(scan_dir: Path) -> list[Path]:
    """Return sorted supported text files under ``scan_dir``, ignoring hidden paths/escapes."""
    if not scan_dir.is_dir():
        return []
    base = scan_dir.resolve()
    discovered: dict[str, Path] = {}
    for candidate in scan_dir.rglob("*"):
        rel_parts = candidate.relative_to(scan_dir).parts
        if any(part.startswith(".") for part in rel_parts):
            continue
        if not candidate.is_file():
            continue
        resolved = candidate.resolve()
        if resolved == base or not resolved.is_relative_to(base):
            continue
        if resolved.suffix.lower() not in SUPPORTED_TEXT_SUFFIXES:
            continue
        rel_key = candidate.relative_to(scan_dir).as_posix()
        discovered[rel_key] = resolved
    return [discovered[key] for key in sorted(discovered)]


def _candidate_within_local_root(local_root: Path, raw_rel: str) -> Path:
    base = local_root.resolve()
    rel_parts = Path(raw_rel).parts
    candidate = base / raw_rel
    if (
        not candidate.exists()
        and base.name == "data"
        and rel_parts[:1] == ("data",)
        and len(rel_parts) > 1
    ):
        candidate = base / Path(*rel_parts[1:])
    return candidate


def resolve_local_file(
    local_root: Path,
    raw_rel: str,
    *,
    error_cls: type[Exception],
) -> tuple[Path, str]:
    """Validate and resolve a manifest-referenced text file inside ``local_root``."""
    if not raw_rel or Path(raw_rel).is_absolute():
        raise error_cls(f"unsafe document path in manifest: {raw_rel!r}")
    rel_parts = Path(raw_rel).parts
    if any(part in {"..", ""} for part in rel_parts):
        raise error_cls(f"unsafe document path in manifest: {raw_rel!r}")

    base = local_root.resolve()
    candidate = _candidate_within_local_root(base, raw_rel)
    target = candidate.resolve()
    if target == base or not target.is_relative_to(base):
        raise error_cls(f"document path escapes corpus root: {raw_rel!r}")
    if not target.is_file():
        raise error_cls(f"missing local corpus file: {raw_rel}")
    if target.suffix.lower() not in SUPPORTED_TEXT_SUFFIXES:
        raise error_cls(
            f"unsupported document type for {raw_rel!r} ({target.suffix or 'no extension'}); "
            "Archon reads Markdown/plain-text directly (.md, .markdown, .txt). "
            "Convert binary documents first (for example with pdf-to-md or Pinax)."
        )
    return target, target.relative_to(base).as_posix()


def has_local_corpus_content(directory: Path) -> bool:
    """Return True when ``directory`` contains a manifest or discoverable text documents."""
    if (directory / "manifest.yml").is_file():
        return True
    extracted = directory / "extracted"
    if extracted.is_dir():
        return bool(discover_text_files(extracted))
    if directory.name != "data":
        return bool(discover_text_files(directory))
    return False


def _read_manifest_dict(
    manifest_path: Path,
    *,
    error_cls: type[Exception],
) -> dict:
    if manifest_path.is_dir():
        raise error_cls(f"manifest path is a directory, expected YAML file: {manifest_path}")
    if not manifest_path.is_file():
        return {}
    try:
        loaded = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise error_cls(f"invalid YAML in {manifest_path}: {exc}") from exc
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise error_cls(f"invalid manifest in {manifest_path}: expected YAML mapping")
    sources = loaded.get("sources")
    if sources is not None and not isinstance(sources, list):
        raise error_cls(f"invalid 'sources' in {manifest_path}: expected YAML list")
    return loaded


def _decode_utf8(path: Path, raw_bytes: bytes, *, error_cls: type[Exception]) -> str:
    try:
        return raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise error_cls(f"document is not valid UTF-8 text: {path} ({exc})") from exc


def _coerce_date(value: object, fallback_path: Path) -> str:
    if value is None or value == "":
        return mtime_iso(fallback_path)
    if hasattr(value, "isoformat"):
        return str(value.isoformat())
    return str(value)


def _load_manifest_curated(
    local_root: Path,
    sources: list,
    *,
    error_cls: type[Exception],
) -> tuple[list[dict], list[dict]]:
    catalog: list[dict] = []
    section_rows: list[dict] = []
    seen_ids: set[str] = set()

    for idx, item in enumerate(sources):
        if not isinstance(item, dict):
            raise error_cls(f"manifest entry at index {idx} must be a mapping")
        if item.get("include") is False or item.get("enabled") is False:
            continue

        extracted_path = item.get("extracted_path")
        raw_entry_path = item.get("path")
        raw_path = item.get("raw_path")
        text_rel = extracted_path or raw_entry_path
        if not isinstance(text_rel, str) or not text_rel.strip():
            entry_label = item.get("id", f"#{idx}")
            raise error_cls(
                f"manifest entry {entry_label!r} is missing 'path' (or 'extracted_path')"
            )

        file_path, rel_posix = resolve_local_file(local_root, text_rel, error_cls=error_cls)
        raw_bytes = file_path.read_bytes()
        text = _decode_utf8(file_path, raw_bytes, error_cls=error_cls)
        md_sha256 = hashlib.sha256(raw_bytes).hexdigest()

        raw_source = item.get("source")
        raw_id = item.get("id")
        if raw_source:
            source_alias = str(raw_source)
        elif raw_id and ":" in str(raw_id):
            source_alias = str(raw_id).split(":", 1)[0]
        else:
            source_alias = "local"

        doc_id = str(raw_id) if raw_id else f"{source_alias}:{rel_posix}"
        if doc_id in seen_ids:
            raise error_cls(f"duplicate document id in manifest: {doc_id!r}")
        seen_ids.add(doc_id)

        expected_md_sha = item.get("markdown_sha256")
        expected_sha = item.get("sha256")
        if expected_md_sha:
            if str(expected_md_sha) != md_sha256:
                raise error_cls(
                    f"markdown_sha256 mismatch for {doc_id!r} ({rel_posix}); "
                    "run 'uv run corpus sync-manifest --refresh' if the edit was intentional"
                )
        elif expected_sha and not extracted_path and not raw_path:
            if str(expected_sha) != md_sha256:
                raise error_cls(
                    f"sha256 mismatch for {doc_id!r} ({rel_posix}); "
                    "run 'uv run corpus sync-manifest --refresh' if the edit was intentional"
                )

        title = str(item["title"]) if item.get("title") else extract_title(
            text, sanitize_stem(rel_posix)
        )
        date = _coerce_date(item.get("date") or item.get("acquisition_date"), file_path)
        revision = str(item["revision"]) if item.get("revision") else revision_token(file_path)
        sha256 = str(expected_sha) if expected_sha else md_sha256

        catalog.append(
            {
                "id": doc_id,
                "path": rel_posix,
                "title": title,
                "source": source_alias,
                "date": date,
                "preview": extract_preview(text),
                "token_estimate": max(1, len(text) // 4),
                "vision_extracted": False,
                "revision": revision,
                "sha256": sha256,
                "markdown_sha256": md_sha256,
            }
        )
        section_rows.extend(parse_sections(doc_id, rel_posix, text))

    return catalog, section_rows


def _load_autodiscovered(
    local_root: Path,
    *,
    error_cls: type[Exception],
) -> tuple[list[dict], list[dict]]:
    base = local_root.resolve()
    extracted = base / "extracted"
    if extracted.is_dir():
        scan_root = extracted.resolve()
        files = discover_text_files(extracted)
    elif base.name == "data":
        scan_root = base
        files = []
    else:
        scan_root = base
        files = discover_text_files(base)

    catalog: list[dict] = []
    section_rows: list[dict] = []
    for file_path in files:
        rel_posix = file_path.relative_to(base).as_posix()
        id_rel = file_path.relative_to(scan_root).as_posix()
        doc_id = f"local:{id_rel}"
        raw_bytes = file_path.read_bytes()
        text = _decode_utf8(file_path, raw_bytes, error_cls=error_cls)
        md_sha256 = hashlib.sha256(raw_bytes).hexdigest()

        catalog.append(
            {
                "id": doc_id,
                "path": rel_posix,
                "title": extract_title(text, sanitize_stem(id_rel)),
                "source": "local",
                "date": mtime_iso(file_path),
                "preview": extract_preview(text),
                "token_estimate": max(1, len(text) // 4),
                "vision_extracted": False,
                "revision": revision_token(file_path),
                "sha256": md_sha256,
                "markdown_sha256": md_sha256,
            }
        )
        section_rows.extend(parse_sections(doc_id, rel_posix, text))

    return catalog, section_rows


def load_local_corpus_data(
    local_root: Path,
    *,
    schema_version: int,
    error_cls: type[Exception],
) -> tuple[dict, list[dict], list[dict]]:
    """Load local manifest-curated or auto-discovered text documents into v2 metadata."""
    base = local_root.resolve()
    manifest_data = _read_manifest_dict(base / "manifest.yml", error_cls=error_cls)
    sources = manifest_data.get("sources")
    if isinstance(sources, list) and len(sources) > 0:
        catalog, section_rows = _load_manifest_curated(base, sources, error_cls=error_cls)
    else:
        catalog, section_rows = _load_autodiscovered(base, error_cls=error_cls)

    catalog.sort(key=lambda item: item["id"])
    digest = compute_release_digest(
        schema_version,
        [
            (item["id"], item["revision"], item["markdown_sha256"], item["path"])
            for item in catalog
        ],
    )
    built_at = max((item["date"] for item in catalog if item["date"]), default=utc_now())
    release_meta = {
        "schema_version": schema_version,
        "release_digest": digest,
        "built_at": built_at,
        "document_count": len(catalog),
        "vision_enabled": False,
        "sources": sorted({item["source"] for item in catalog}),
        "producer": LOCAL_PRODUCER,
    }
    return release_meta, catalog, section_rows


def build_local_release(
    local_root: Path,
    output_dir: Path,
    *,
    schema_version: int,
    force: bool = False,
    error_cls: type[Exception],
) -> dict:
    """Materialize a local corpus into a standalone v2 evidence release directory."""
    if not local_root.is_dir():
        raise error_cls(f"local source directory not found: {local_root}")
    if output_dir.is_symlink():
        raise error_cls(f"refusing to write release through symlink: {output_dir}")
    if output_dir.is_file():
        raise error_cls(f"output path is an existing file, expected directory: {output_dir}")

    src = local_root.resolve()
    out = output_dir.resolve()
    if out == src or src.is_relative_to(out):
        raise error_cls(f"output directory {out} must not overlap source directory {src}")
    extracted_dir = src / "extracted"
    if out == extracted_dir or extracted_dir.is_relative_to(out):
        raise error_cls(f"output directory {out} must not overwrite {extracted_dir}")

    if out.is_dir():
        existing_release = out / "release.json"
        if existing_release.is_file():
            refusal_msg = (
                f"refusing to overwrite external release at {out}; "
                "choose a different --output path"
            )
            try:
                existing_meta = json.loads(existing_release.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise error_cls(refusal_msg) from exc
            if (
                not isinstance(existing_meta, dict)
                or existing_meta.get("producer") != LOCAL_PRODUCER
            ):
                raise error_cls(refusal_msg)
        elif any(out.iterdir()) and not force:
            raise error_cls(
                f"output directory {out} is not empty; pass --force or choose a clean directory"
            )

    _, catalog, section_rows = load_local_corpus_data(
        src, schema_version=schema_version, error_cls=error_cls
    )

    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=f".{out.name}.") as tmp:
        tmp_path = Path(tmp)
        staged = tmp_path / "release"
        staged_extracted = staged / "extracted"
        staged_indices = staged / "indices"
        staged_extracted.mkdir(parents=True, exist_ok=True)
        staged_indices.mkdir(parents=True, exist_ok=True)

        file_by_doc_id: dict[str, str] = {}
        remapped_catalog: list[dict] = []
        for item in catalog:
            src_file, _ = resolve_local_file(src, item["path"], error_cls=error_cls)
            rel_name = release_filename(item["id"], item["path"], item["markdown_sha256"])
            file_rel = f"extracted/{rel_name}"
            file_by_doc_id[item["id"]] = file_rel
            (staged_extracted / rel_name).write_bytes(src_file.read_bytes())
            remapped_catalog.append({**item, "path": file_rel})

        remapped_sections = [
            {**row, "file": file_by_doc_id[row["document_id"]]}
            for row in section_rows
        ]

        digest = compute_release_digest(
            schema_version,
            [
                (
                    item["id"],
                    item["revision"],
                    item["markdown_sha256"],
                    Path(item["path"]).name,
                )
                for item in remapped_catalog
            ],
        )
        release_meta = {
            "schema_version": schema_version,
            "release_digest": digest,
            "built_at": utc_now(),
            "document_count": len(remapped_catalog),
            "vision_enabled": False,
            "sources": sorted({item["source"] for item in remapped_catalog}),
            "producer": LOCAL_PRODUCER,
        }

        (staged_indices / "catalog.json").write_text(
            json.dumps(remapped_catalog, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        (staged_indices / "visuals.json").write_text("[]\n", encoding="utf-8")
        pl.DataFrame(remapped_sections, schema=SECTIONS_SCHEMA).write_parquet(
            staged_indices / "sections.parquet"
        )
        (staged / "release.json").write_text(
            json.dumps(release_meta, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        if out.exists():
            backup = tmp_path / "previous"
            out.rename(backup)
        staged.rename(out)

    return {**release_meta, "output": str(out)}


def _resolve_manifest_entry_path(
    manifest_base: Path,
    raw_rel: str,
    *,
    error_cls: type[Exception],
) -> Path:
    if not raw_rel or Path(raw_rel).is_absolute():
        raise error_cls(f"unsafe document path in manifest: {raw_rel!r}")
    if any(part in {"..", ""} for part in Path(raw_rel).parts):
        raise error_cls(f"unsafe document path in manifest: {raw_rel!r}")
    candidate = _candidate_within_local_root(manifest_base, raw_rel)
    resolved = candidate.resolve()
    if resolved == manifest_base or not resolved.is_relative_to(manifest_base):
        raise error_cls(f"document path escapes manifest root: {raw_rel!r}")
    return resolved


def sync_local_manifest(
    manifest_path: Path,
    scan_dir: Path,
    *,
    project_root: Path,
    source: str = "local",
    refresh: bool = False,
    prune: bool = False,
    dry_run: bool = False,
    error_cls: type[Exception],
) -> dict:
    """Discover local text documents and synchronize ``data/manifest.yml``."""
    proj = project_root.resolve()
    manifest_base = manifest_path.parent.resolve()
    manifest = _read_manifest_dict(manifest_path, error_cls=error_cls)
    if not manifest:
        manifest = {
            "project": proj.name,
            "classification": "internal",
            "sources": [],
        }
    elif manifest.get("sources") is None:
        manifest["sources"] = []

    existing_sources: list = manifest["sources"]
    new_sources: list[dict] = []
    seen_paths: set[Path] = set()
    used_ids: set[str] = set()
    missing: list[str] = []
    added = 0
    updated = 0
    pruned = 0
    unchanged = 0

    for idx, item in enumerate(existing_sources):
        if not isinstance(item, dict):
            raise error_cls(f"manifest entry at index {idx} must be a mapping")
        entry = dict(item)
        text_rel = entry.get("extracted_path") or entry.get("path")
        target: Path | None = None
        if isinstance(text_rel, str) and text_rel.strip():
            target = _resolve_manifest_entry_path(manifest_base, text_rel, error_cls=error_cls)
            if not target.is_file():
                if prune:
                    pruned += 1
                    continue
                missing.append(str(entry.get("id") or text_rel))
                unchanged += 1
                if entry.get("id"):
                    used_ids.add(str(entry["id"]))
                new_sources.append(entry)
                continue
            seen_paths.add(target)

        changed = False
        if refresh and target is not None and target.suffix.lower() in SUPPORTED_TEXT_SUFFIXES:
            raw_bytes = target.read_bytes()
            _decode_utf8(target, raw_bytes, error_cls=error_cls)
            actual_sha = hashlib.sha256(raw_bytes).hexdigest()
            is_direct_text = not entry.get("raw_path") and not entry.get("extracted_path")
            if is_direct_text and entry.get("sha256") != actual_sha:
                entry["sha256"] = actual_sha
                entry["date"] = mtime_iso(target)
                changed = True
            existing_md_sha = entry.get("markdown_sha256")
            if existing_md_sha is not None and existing_md_sha != actual_sha:
                entry["markdown_sha256"] = actual_sha
                entry["date"] = mtime_iso(target)
                changed = True

        if changed:
            updated += 1
        else:
            unchanged += 1

        if entry.get("id"):
            used_ids.add(str(entry["id"]))
        new_sources.append(entry)

    scan_resolved = scan_dir.resolve() if scan_dir.is_dir() else scan_dir
    for resolved_file in discover_text_files(scan_dir):
        if resolved_file in seen_paths:
            continue
        rel_from_scan = resolved_file.relative_to(scan_resolved).as_posix()
        if resolved_file.is_relative_to(proj):
            stored_path = resolved_file.relative_to(proj).as_posix()
        elif resolved_file.is_relative_to(manifest_base):
            stored_path = resolved_file.relative_to(manifest_base).as_posix()
        else:
            raise error_cls(
                f"discovered file {resolved_file} is outside project root {proj} "
                f"and manifest directory {manifest_base}"
            )

        base_id = f"{source}:{rel_from_scan}"
        doc_id = base_id
        suffix_idx = 2
        while doc_id in used_ids:
            doc_id = f"{base_id}#{suffix_idx}"
            suffix_idx += 1
        used_ids.add(doc_id)

        raw_bytes = resolved_file.read_bytes()
        text = _decode_utf8(resolved_file, raw_bytes, error_cls=error_cls)
        new_sources.append(
            {
                "id": doc_id,
                "path": stored_path,
                "title": extract_title(text, sanitize_stem(rel_from_scan)),
                "source": source,
                "date": mtime_iso(resolved_file),
                "media_type": media_type_for(resolved_file),
                "sha256": hashlib.sha256(raw_bytes).hexdigest(),
            }
        )
        seen_paths.add(resolved_file)
        added += 1

    manifest["sources"] = new_sources
    if not dry_run:
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(
            yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )

    return {
        "manifest": str(manifest_path),
        "added": added,
        "updated": updated,
        "pruned": pruned,
        "unchanged": unchanged,
        "missing": missing,
        "total": len(new_sources),
        "dry_run": dry_run,
    }
