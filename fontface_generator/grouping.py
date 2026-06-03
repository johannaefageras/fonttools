from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from fontface_generator.models import (
    FaceConfig,
    FaceMetadata,
    FamilyGroup,
    GeneratorConfig,
    Source,
)

SOURCE_ORDER = {"woff2": 0, "woff": 1, "ttf": 2, "otf": 3}
STYLE_ORDER = {"normal": 0, "italic": 1}

WidthKey = tuple[str, ...]
FaceKey = tuple[str, int | tuple[int, int], str, WidthKey]


def group_faces(
    metadata: list[FaceMetadata],
    config: GeneratorConfig,
    additional_sources: dict[Path, list[Source]] | None = None,
    source_replacements: dict[Path, Source] | None = None,
    require_override_match: bool = True,
) -> list[FamilyGroup]:
    """Group extracted faces into deterministic family groups.

    ``require_override_match`` raises when an override never matches a face. It
    must stay False when grouping a single family out of a multi-family run,
    since other families' overrides will legitimately not match here.
    """

    sources_by_path = additional_sources or {}
    replacements_by_path = source_replacements or {}
    faces_by_key: dict[FaceKey, FaceConfig] = {}

    for face in metadata:
        key = _face_key(face)
        source_list = [
            replacements_by_path.get(face.path, Source(path=face.path, format=face.format))
        ]
        source_list.extend(sources_by_path.get(face.path, []))

        if key not in faces_by_key:
            family, weight, style, _width = key
            font_stretch, oblique = _face_descriptors(face)
            faces_by_key[key] = FaceConfig(
                family=family,
                weight=weight,
                style=style,
                sources=source_list,
                font_display=config.font_display,
                font_stretch=font_stretch,
                oblique=oblique,
            )
        else:
            faces_by_key[key].sources.extend(source_list)

    grouped: dict[str, list[FaceConfig]] = defaultdict(list)
    for face in faces_by_key.values():
        unique_sources = _unique_sources(face.sources)
        face.sources = unique_sources
        grouped[face.family].append(face)

    families = [
        FamilyGroup(family=family, faces=sorted(faces, key=_face_sort_key))
        for family, faces in sorted(grouped.items())
    ]
    return _apply_overrides(families, config.overrides, require_override_match)


def _face_key(face: FaceMetadata) -> FaceKey:
    if face.is_variable and "wght" in face.axes:
        min_weight, max_weight = face.axes["wght"]
        weight: int | tuple[int, int] = (round(min_weight), round(max_weight))
    else:
        weight = face.weight
    return (face.family, weight, face.style, _width_key(face))


def _width_key(face: FaceMetadata) -> WidthKey:
    """Width discriminator so distinct widths under one family stay separate."""
    if face.is_variable and "wdth" in face.axes:
        low, high = face.axes["wdth"]
        return ("range", str(round(low)), str(round(high)))
    return ("class", str(face.width_class))


# OS/2.usWidthClass -> CSS font-stretch percentage (OpenType spec mapping).
WIDTH_CLASS_PERCENT: dict[int, str] = {
    1: "50%",
    2: "62.5%",
    3: "75%",
    4: "87.5%",
    5: "100%",
    6: "112.5%",
    7: "125%",
    8: "150%",
    9: "200%",
}


def _face_descriptors(face: FaceMetadata) -> tuple[str | None, str | None]:
    """Derive CSS `font-stretch` and oblique `font-style` values for a face.

    Returns ``(font_stretch, oblique)``. A variable `wdth` axis maps directly to
    a percentage range; otherwise a non-normal static `OS/2.usWidthClass` is
    mapped to a single percentage (normal width emits nothing, to avoid clutter).
    `slnt` uses OpenType's counter-clockwise convention, the opposite of CSS
    `oblique` (clockwise-positive), so both endpoints are negated and re-ordered.
    `ital`, `opsz`, and custom axes are intentionally ignored.
    """
    oblique: str | None = None
    if face.is_variable and "slnt" in face.axes:
        low, high = sorted(-value for value in face.axes["slnt"])
        oblique = _range_descriptor(_num(low) + "deg", _num(high) + "deg")

    font_stretch: str | None = None
    if face.is_variable and "wdth" in face.axes:
        low, high = face.axes["wdth"]
        font_stretch = _range_descriptor(_num(low) + "%", _num(high) + "%")
    elif face.width_class != 5:
        font_stretch = WIDTH_CLASS_PERCENT.get(face.width_class)

    return font_stretch, oblique


def _range_descriptor(low: str, high: str) -> str:
    return low if low == high else f"{low} {high}"


def _num(value: float) -> str:
    text = f"{value:g}"
    return "0" if text == "-0" else text


def _unique_sources(sources: list[Source]) -> list[Source]:
    seen_formats: set[str] = set()
    unique: list[Source] = []
    ordered_sources = sorted(
        sources, key=lambda source: (SOURCE_ORDER[source.format], str(source.path))
    )
    for source in ordered_sources:
        if source.format in seen_formats:
            continue
        seen_formats.add(source.format)
        unique.append(source)
    return unique


def _face_sort_key(face: FaceConfig) -> tuple[int, int, int, str]:
    if isinstance(face.weight, int):
        start = face.weight
        end = face.weight
    else:
        start, end = face.weight
    return (start, end, STYLE_ORDER.get(face.style, 99), face.family)


def _override_key(face: FaceConfig) -> str:
    if isinstance(face.weight, int):
        weight = str(face.weight)
    else:
        weight = f"{face.weight[0]} {face.weight[1]}"
    return f"{face.family}|{weight}|{face.style}"


def _apply_overrides(
    families: list[FamilyGroup],
    overrides: dict[str, dict[str, Any]],
    require_match: bool = True,
) -> list[FamilyGroup]:
    if not overrides:
        return families

    matched: set[str] = set()
    new_families: list[FamilyGroup] = []
    for family in families:
        new_faces: list[FaceConfig] = []
        for face in family.faces:
            key = _override_key(face)
            patch = overrides.get(key)
            if patch is None:
                new_faces.append(face)
                continue
            matched.add(key)
            data = face.model_dump()
            data.update(patch)
            new_faces.append(FaceConfig.model_validate(data))
        new_families.append(FamilyGroup(family=family.family, faces=new_faces))

    if require_match:
        unmatched = sorted(set(overrides) - matched)
        if unmatched:
            raise ValueError(
                f"overrides did not match any face: {', '.join(unmatched)}"
            )

    regrouped: dict[str, list[FaceConfig]] = defaultdict(list)
    for family in new_families:
        for face in family.faces:
            regrouped[face.family].append(face)
    return [
        FamilyGroup(family=family, faces=sorted(faces, key=_face_sort_key))
        for family, faces in sorted(regrouped.items())
    ]
