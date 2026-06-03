from __future__ import annotations

from pathlib import Path
import re

from fontTools.ttLib import TTFont

from fontface_generator.models import FaceMetadata, FontFormat

FORMAT_BY_EXTENSION: dict[str, FontFormat] = {
    ".woff2": "woff2",
    ".woff": "woff",
    ".ttf": "ttf",
    ".otf": "otf",
}

WEIGHT_NAMES: tuple[tuple[str, int], ...] = (
    ("extra black", 950),
    ("extrablack", 950),
    ("ultra black", 950),
    ("ultrablack", 950),
    ("hairline", 50),
    ("extra light", 200),
    ("extralight", 200),
    ("ultra light", 200),
    ("ultralight", 200),
    ("semi bold", 600),
    ("semibold", 600),
    ("demi bold", 600),
    ("demibold", 600),
    ("extra bold", 800),
    ("extrabold", 800),
    ("ultra bold", 800),
    ("ultrabold", 800),
    ("thin", 100),
    ("light", 300),
    ("regular", 400),
    ("normal", 400),
    ("book", 400),
    ("medium", 500),
    ("bold", 700),
    ("black", 900),
    ("heavy", 900),
)


def extract(path: Path) -> FaceMetadata:
    """Read font metadata without writing files or printing output."""

    font_path = Path(path)
    try:
        font_format = FORMAT_BY_EXTENSION[font_path.suffix.lower()]
    except KeyError as exc:
        raise ValueError(f"unsupported font extension: {font_path.suffix}") from exc

    with TTFont(font_path) as font:
        family = _name(font, 16) or _name(font, 1) or font_path.stem
        subfamily = _name(font, 17) or _name(font, 2) or "Regular"
        weight = _extract_weight(font, subfamily, font_path, family)
        style = "italic" if _is_italic(font, subfamily) else "normal"
        axes = _extract_axes(font)
        width_class = _extract_width_class(font)

    return FaceMetadata(
        family=family,
        subfamily=subfamily,
        weight=weight,
        style=style,
        format=font_format,
        path=font_path.resolve(),
        is_variable=bool(axes),
        axes=axes,
        width_class=width_class,
    )


def _name(font: TTFont, name_id: int) -> str | None:
    if "name" not in font:
        return None
    names = font["name"].getName(name_id, 3, 1, 0x409)
    if names is not None:
        return names.toUnicode().strip() or None
    for record in font["name"].names:
        if record.nameID == name_id:
            value = record.toUnicode().strip()
            if value:
                return value
    return None


def _extract_weight(font: TTFont, subfamily: str, path: Path, family: str) -> int:
    filename_weight = _weight_from_text(_strip_family(path.stem, family))
    if filename_weight is not None:
        return filename_weight

    if "OS/2" in font and hasattr(font["OS/2"], "usWeightClass"):
        weight = int(font["OS/2"].usWeightClass)
        if 1 <= weight <= 1000:
            return weight

    subfamily_weight = _weight_from_text(subfamily)
    if subfamily_weight is not None:
        return subfamily_weight
    return 400


def _weight_from_text(text: str) -> int | None:
    normalized = _normalize_weight_text(text)
    for name, weight in WEIGHT_NAMES:
        pattern = rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])"
        if re.search(pattern, normalized):
            return weight
    return None


def _strip_family(stem: str, family: str) -> str:
    """Drop family-name tokens so a family like "LightHouse" cannot leak a weight."""
    family_tokens = set(_normalize_weight_text(family).split())
    kept = [
        token
        for token in _normalize_weight_text(stem).split()
        if token not in family_tokens
    ]
    return " ".join(kept)


def _normalize_weight_text(text: str) -> str:
    with_spaced_camel = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)
    normalized = re.sub(r"[^A-Za-z0-9]+", " ", with_spaced_camel)
    return re.sub(r"\s+", " ", normalized).strip().casefold()


def _is_italic(font: TTFont, subfamily: str) -> bool:
    if "OS/2" in font and int(getattr(font["OS/2"], "fsSelection", 0)) & 0x01:
        return True
    if "head" in font and int(getattr(font["head"], "macStyle", 0)) & 0x02:
        return True
    return "italic" in subfamily.casefold()


def _extract_width_class(font: TTFont) -> int:
    if "OS/2" in font and hasattr(font["OS/2"], "usWidthClass"):
        value = int(font["OS/2"].usWidthClass)
        if 1 <= value <= 9:
            return value
    return 5


def _extract_axes(font: TTFont) -> dict[str, tuple[float, float]]:
    if "fvar" not in font:
        return {}
    return {
        axis.axisTag: (float(axis.minValue), float(axis.maxValue))
        for axis in font["fvar"].axes
    }
