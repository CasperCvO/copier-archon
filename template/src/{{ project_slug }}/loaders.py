from collections.abc import Iterator
from hashlib import sha256
from pathlib import Path

from .models import Document


def load_markdown_documents(root: Path) -> Iterator[Document]:
    for path in sorted(root.rglob("*.md")):
        raw = path.read_bytes()
        yield Document(
            source_path=path.relative_to(root).as_posix(),
            content=raw.decode("utf-8"),
            sha256=sha256(raw).hexdigest(),
            size_bytes=len(raw),
        )
