from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

FontFormat = Literal["woff2", "woff", "ttf", "otf"]
ConflictType = Literal["duplicate", "gap"]


class Source(BaseModel):
    path: Path
    format: FontFormat


class FaceMetadata(BaseModel):
    """Raw values read from a font file. Source of generated defaults."""

    family: str
    subfamily: str
    weight: int
    style: Literal["normal", "italic"]
    format: FontFormat
    path: Path
    is_variable: bool
    axes: dict[str, tuple[float, float]] = Field(default_factory=dict)
    # OS/2.usWidthClass, 1-9; 5 (normal) when absent or out of range.
    width_class: int = 5

    @field_validator("weight")
    @classmethod
    def validate_weight(cls, value: int) -> int:
        if not 1 <= value <= 1000:
            raise ValueError("weight must be between 1 and 1000")
        return value


class FaceConfig(BaseModel):
    """One rendered @font-face rule."""

    family: str
    weight: int | tuple[int, int]
    style: str
    sources: list[Source]
    font_display: str = "swap"
    unicode_range: str | None = None
    # Derived from variable-font axes. font_stretch comes from `wdth`; oblique
    # holds the angle range from `slnt` and, when set, replaces `style` in the
    # rendered `font-style` descriptor.
    font_stretch: str | None = None
    oblique: str | None = None

    @field_validator("weight")
    @classmethod
    def validate_weight(cls, value: int | tuple[int, int]) -> int | tuple[int, int]:
        if isinstance(value, int):
            if not 1 <= value <= 1000:
                raise ValueError("weight must be between 1 and 1000")
            return value
        if len(value) != 2:
            raise ValueError("weight range must contain two values")
        start, end = value
        if not 1 <= start <= end <= 1000:
            raise ValueError("weight range must be ordered and between 1 and 1000")
        return value

    @field_validator("sources")
    @classmethod
    def require_sources(cls, value: list[Source]) -> list[Source]:
        if not value:
            raise ValueError("at least one source is required")
        return value


class FamilyGroup(BaseModel):
    family: str
    faces: list[FaceConfig]


class GeneratorConfig(BaseModel):
    input_paths: list[Path]
    output_css: Path
    base_url: str = ""
    convert_to: list[Literal["woff2", "woff"]] = Field(default_factory=list)
    font_display: str = "swap"
    overrides: dict[str, dict[str, Any]] = Field(default_factory=dict)

    @field_validator("input_paths")
    @classmethod
    def require_input_paths(cls, value: list[Path]) -> list[Path]:
        if not value:
            raise ValueError("at least one input path is required")
        return value

    @field_validator("convert_to")
    @classmethod
    def normalize_convert_to(cls, value: list[str]) -> list[str]:
        seen: set[str] = set()
        ordered: list[str] = []
        for item in value:
            if item not in seen:
                seen.add(item)
                ordered.append(item)
        return ordered

    @model_validator(mode="after")
    def validate_overrides(self) -> GeneratorConfig:
        # Every descriptor on a face is overridable. Deriving the allow-list from
        # the model keeps it from drifting as FaceConfig gains fields.
        allowed_fields = set(FaceConfig.model_fields)
        for key, patch in self.overrides.items():
            if len(key.split("|")) != 3:
                raise ValueError(
                    f"override key {key!r} must be in the form 'family|weight|style'"
                )
            unknown = set(patch) - allowed_fields
            if unknown:
                names = ", ".join(sorted(unknown))
                raise ValueError(f"override {key!r} has unsupported fields: {names}")
        return self


class Conflict(BaseModel):
    type: ConflictType
    family: str
    detail: str


class GenerationResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    css: str
    css_path: Path
    css_files: list[Path] = Field(default_factory=list)
    families: list[FamilyGroup]
    conflicts: list[Conflict]
    written_files: list[Path] = Field(default_factory=list)
