from __future__ import annotations

from pathlib import Path

SUPPORTED_EXTENSIONS = {".ttf", ".otf", ".woff", ".woff2"}


def discover(input_paths: list[Path]) -> list[Path]:
    """Return sorted, deduplicated font files from files and recursive directories."""

    found: set[Path] = set()
    for input_path in input_paths:
        path = Path(input_path)
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS:
            found.add(path.resolve())
            continue
        if not path.is_dir():
            continue
        for child in path.rglob("*"):
            if child.is_file() and child.suffix.lower() in SUPPORTED_EXTENSIONS:
                found.add(child.resolve())
    return sorted(found, key=lambda item: str(item))
