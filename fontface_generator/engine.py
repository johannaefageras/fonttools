from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import shutil
import re

from fontface_generator.conflicts import detect_conflicts
from fontface_generator.conversion import convert
from fontface_generator.discovery import discover
from fontface_generator.extraction import extract
from fontface_generator.grouping import group_faces, _width_key
from fontface_generator.models import (
    FaceMetadata,
    FamilyGroup,
    GenerationResult,
    GeneratorConfig,
    Source,
)
from fontface_generator.rendering import render_css


def generate(config: GeneratorConfig) -> GenerationResult:
    """Generate CSS and optional converted font files from the supplied config."""

    font_paths = discover(config.input_paths)
    metadata = _extract_all(font_paths)
    if not metadata:
        raise ValueError("no readable font files found")

    conflicts = detect_conflicts(metadata)
    root, css_name = _resolve_output_root(config.output_css)
    all_families = group_faces(metadata, config)

    written_files: list[Path] = []
    family_css_files: list[Path] = []
    rendered_families: list[FamilyGroup] = []
    for family_metadata in _metadata_by_family(metadata):
        family = family_metadata[0].family
        family_dir = root / _slug(family)
        css_path = family_dir / css_name
        font_dir = family_dir / "fonts"
        font_dir.mkdir(parents=True, exist_ok=True)

        stems = _target_stems(family_metadata)
        source_replacements, copied_files = _copy_original_sources(
            family_metadata, font_dir, stems
        )
        additional_sources, converted_files = _convert_requested(
            family_metadata, config, font_dir, stems
        )
        families = group_faces(
            family_metadata,
            config,
            additional_sources=additional_sources,
            source_replacements=source_replacements,
            require_override_match=False,
        )
        css = render_css(families, base_url=config.base_url, output_dir=css_path.parent)
        css_path.write_text(css, encoding="utf-8")
        family_css_files.append(css_path.resolve())
        rendered_families.extend(families)
        written_files.extend(copied_files + converted_files + [css_path.resolve()])

    # Write the combined stylesheet at the path the user actually requested, with
    # URLs relative to the output root so every family's fonts resolve correctly.
    root.mkdir(parents=True, exist_ok=True)
    combined_path = (root / css_name).resolve()
    combined_css = render_css(rendered_families, base_url=config.base_url, output_dir=root)
    combined_path.write_text(combined_css, encoding="utf-8")
    written_files.append(combined_path)

    css_files = sorted(
        set(family_css_files) | {combined_path}, key=lambda item: str(item)
    )

    return GenerationResult(
        css=combined_css,
        css_path=combined_path,
        css_files=css_files,
        families=all_families,
        conflicts=conflicts,
        written_files=sorted(set(written_files), key=lambda item: str(item)),
    )


def _extract_all(paths: list[Path]) -> list[FaceMetadata]:
    metadata: list[FaceMetadata] = []
    for path in paths:
        try:
            metadata.append(extract(path))
        except Exception:
            continue
    return metadata


def _resolve_output_root(requested_css: Path) -> tuple[Path, str]:
    css_name = requested_css.name if requested_css.suffix.lower() == ".css" else "fonts.css"
    root = requested_css.parent if requested_css.suffix.lower() == ".css" else requested_css
    return root, css_name


def _metadata_by_family(metadata: list[FaceMetadata]) -> list[list[FaceMetadata]]:
    grouped: dict[str, list[FaceMetadata]] = defaultdict(list)
    for face in metadata:
        grouped[face.family].append(face)
    return [grouped[family] for family in sorted(grouped)]


def _slug(value: str) -> str:
    normalized = re.sub(r"[^A-Za-z0-9]+", "-", value.strip().casefold())
    return normalized.strip("-") or "font-family"


def _convert_requested(
    metadata: list[FaceMetadata],
    config: GeneratorConfig,
    output_dir: Path,
    stems: dict[Path, str],
) -> tuple[dict[Path, list[Source]], list[Path]]:
    if not config.convert_to:
        return {}, []

    existing_formats = _existing_formats(metadata)
    additional_sources: dict[Path, list[Source]] = defaultdict(list)
    written_files: list[Path] = []
    for face in _canonical_faces_by_format(metadata):
        if face.format not in {"ttf", "otf"}:
            continue
        requested = [
            target
            for target in config.convert_to
            if target not in existing_formats[_equivalence_key(face)]
        ]
        if not requested:
            continue
        new_sources = convert(face.path, requested, output_dir, stem=stems[face.path])
        additional_sources[face.path].extend(new_sources)
        written_files.extend(source.path.resolve() for source in new_sources)
    return dict(additional_sources), sorted(set(written_files), key=lambda item: str(item))


def _copy_original_sources(
    metadata: list[FaceMetadata], output_dir: Path, stems: dict[Path, str]
) -> tuple[dict[Path, Source], list[Path]]:
    replacements: dict[Path, Source] = {}
    written_files: list[Path] = []
    for face in _canonical_faces_by_format(metadata):
        target = output_dir / f"{stems[face.path]}{face.path.suffix}"
        if face.path.resolve() != target.resolve():
            shutil.copy2(face.path, target)
            written_files.append(target.resolve())
        replacements[face.path] = Source(path=target.resolve(), format=face.format)
    return replacements, sorted(set(written_files), key=lambda item: str(item))


def _target_stems(metadata: list[FaceMetadata]) -> dict[Path, str]:
    """Assign each face a unique output stem within its family's ``fonts/`` dir.

    All formats of one face (e.g. ``Font.ttf`` + ``Font.woff2``) share a stem so
    they stay grouped, while distinct faces that happen to share a file name
    (e.g. ``a/Font.ttf`` and ``b/Font.ttf``) are disambiguated so they cannot
    overwrite one another. Stems are assigned in sorted-path order for stability.
    """
    faces_by_key: dict[tuple[str, int | tuple[int, int], str], list[FaceMetadata]] = (
        defaultdict(list)
    )
    for face in metadata:
        faces_by_key[_equivalence_key(face)].append(face)

    stems: dict[Path, str] = {}
    used: set[str] = set()
    ordered_keys = sorted(
        faces_by_key, key=lambda key: min(str(f.path) for f in faces_by_key[key])
    )
    for key in ordered_keys:
        faces = faces_by_key[key]
        base = min(faces, key=lambda f: str(f.path)).path.stem
        candidate = base
        suffix = 2
        while candidate in used:
            candidate = f"{base}-{suffix}"
            suffix += 1
        used.add(candidate)
        for face in faces:
            stems[face.path] = candidate
    return stems


def _canonical_faces_by_format(metadata: list[FaceMetadata]) -> list[FaceMetadata]:
    faces_by_key: dict[tuple[str, int | tuple[int, int], str, str], FaceMetadata] = {}
    for face in sorted(metadata, key=lambda item: str(item.path)):
        key = (*_equivalence_key(face), face.format)
        faces_by_key.setdefault(key, face)
    return list(faces_by_key.values())


def _existing_formats(metadata: list[FaceMetadata]) -> dict[tuple[str, int | tuple[int, int], str], set[str]]:
    formats: dict[tuple[str, int | tuple[int, int], str], set[str]] = defaultdict(set)
    for face in metadata:
        formats[_equivalence_key(face)].add(face.format)
    return formats


def _equivalence_key(
    face: FaceMetadata,
) -> tuple[str, int | tuple[int, int], str, tuple[str, ...]]:
    if face.is_variable and "wght" in face.axes:
        min_weight, max_weight = face.axes["wght"]
        weight: int | tuple[int, int] = (round(min_weight), round(max_weight))
    else:
        weight = face.weight
    # Share grouping's width discriminator so copy/convert/dedup split faces the
    # same way rendering does; otherwise width variants lose sources.
    return (face.family, weight, face.style, _width_key(face))
