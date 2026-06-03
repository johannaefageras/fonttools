# FontFace Generator Implementation Plan

## Summary
Build a clean Python 3.11+ package implementing the engine and CLI described in `fontface-generator-brief.md`. The first deliverable will be a pure, importable font-face generation engine plus a Typer CLI; no web UI, FastAPI server, or runtime network behavior will be added.

## Key Decisions
- Converted `.woff` / `.woff2` files will be written beside `GeneratorConfig.output_css`.
- Tests will generate minimal fonts dynamically with `fontTools`; no committed binary font fixtures for v1.
- Overrides will be validated patches: unknown override keys, malformed override identifiers, or invalid patched values should raise a clear configuration error.
- Package scaffold will use `pyproject.toml` with `setuptools` and expose a console script named `fontface`.
- Runtime output writes are limited to explicitly requested/generated outputs: CSS file and optional converted fonts.

## Public API And Models
- Main public entrypoint: `from fontface_generator.engine import generate`.
- Pydantic v2 models define sources, extracted metadata, face config, family groups, conflicts, generator config, and generation results.
- Mutable defaults use `Field(default_factory=...)`.
- Overrides are keyed as `"family|weight|style"` and may patch only `FaceConfig` fields.

## Test Plan
- Use `pytest`.
- Generate minimal test fonts dynamically with `fontTools`.
- Cover discovery, extraction, grouping, conflicts, rendering, overrides, conversion, CLI smoke behavior, and headless engine import.
