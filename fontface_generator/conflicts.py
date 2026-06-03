from __future__ import annotations

from collections import Counter, defaultdict

from fontface_generator.models import Conflict, FaceMetadata

STANDARD_WEIGHTS = tuple(range(100, 1000, 100))


def detect_conflicts(metadata: list[FaceMetadata]) -> list[Conflict]:
    conflicts: list[Conflict] = []
    conflicts.extend(_duplicate_conflicts(metadata))
    conflicts.extend(_gap_conflicts(metadata))
    return conflicts


def _duplicate_conflicts(metadata: list[FaceMetadata]) -> list[Conflict]:
    counter: Counter[tuple[str, int, str, str]] = Counter(
        (face.family, face.weight, face.style, face.format) for face in metadata
    )
    conflicts: list[Conflict] = []
    for (family, weight, style, font_format), count in sorted(counter.items()):
        if count > 1:
            conflicts.append(
                Conflict(
                    type="duplicate",
                    family=family,
                    detail=(
                        f"{count} files resolve to {family} {weight} "
                        f"{style} in {font_format} format"
                    ),
                )
            )
    return conflicts


def _gap_conflicts(metadata: list[FaceMetadata]) -> list[Conflict]:
    weights_by_family_style: dict[tuple[str, str], set[int]] = defaultdict(set)
    for face in metadata:
        if not face.is_variable:
            weights_by_family_style[(face.family, face.style)].add(face.weight)

    conflicts: list[Conflict] = []
    for (family, style), weights in sorted(weights_by_family_style.items()):
        if len(weights) < 2:
            continue
        low, high = min(weights), max(weights)
        # Non-standard weights (e.g. 950) still anchor the range, so intermediate
        # standard rungs they span are reported as missing.
        missing = [
            weight
            for weight in STANDARD_WEIGHTS
            if low < weight < high and weight not in weights
        ]
        if missing:
            conflicts.append(
                Conflict(
                    type="gap",
                    family=family,
                    detail=(
                        f"{style} weights present: "
                        f"{', '.join(map(str, sorted(weights)))}; "
                        f"missing: {', '.join(map(str, missing))}"
                    ),
                )
            )
    return conflicts
