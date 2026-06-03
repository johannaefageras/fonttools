from __future__ import annotations

from pathlib import Path

from fontTools.ttLib import TTFont

from fontface_generator.models import Source


def convert(
    path: Path, formats: list[str], out_dir: Path, stem: str | None = None
) -> list[Source]:
    """Convert a ttf/otf font to requested web formats in out_dir.

    ``stem`` overrides the output base name, letting callers avoid collisions
    between distinct sources that happen to share a file name.
    """

    source_path = Path(path)
    if source_path.suffix.lower() not in {".ttf", ".otf"}:
        return []

    target_stem = stem or source_path.stem
    out_dir.mkdir(parents=True, exist_ok=True)
    sources: list[Source] = []
    for font_format in formats:
        if font_format not in {"woff2", "woff"}:
            raise ValueError(f"unsupported conversion format: {font_format}")
        target = out_dir / f"{target_stem}.{font_format}"
        with TTFont(source_path) as font:
            font.flavor = font_format
            font.save(target)
        sources.append(Source(path=target.resolve(), format=font_format))
    return sources
