# Configurable face descriptors + config schema export

**Date:** 2026-06-03
**Status:** Approved (pending spec review)

## Goal

Make the `GeneratorConfig` data model the complete, machine-readable contract
for the future UI, doing the cheap, high-value parts now while the engine is
fresh. Two concrete deliverables:

1. Every descriptor on a `FaceConfig` is overridable via `GeneratorConfig.overrides`.
2. The config schema is exported so a future UI can render forms against it.

This is the "build the config model now, defer the UI affordances" decision: the
schema is the contract between the engine and any future front-end (CLI, JSON,
UI), so we lock it down and exercise it through the existing CLI/JSON paths.

## Background / current state

- `GeneratorConfig` (`fontface_generator/models.py`) is already a Pydantic model
  driven through a `--config` JSON file in the CLI. A future UI is just another
  front-end that builds a `GeneratorConfig` and calls `engine.generate()`.
- `GeneratorConfig.overrides` is a dict keyed `family|weight|style`, applied per
  face in `grouping._apply_overrides`.
- `FaceConfig` has eight fields: `family`, `weight`, `style`, `sources`,
  `font_display`, `unicode_range`, `font_stretch`, `oblique`.
- **Bug being fixed:** the override allow-list in `GeneratorConfig.validate_overrides`
  hardcodes only six of those (`family, weight, style, sources, font_display,
  unicode_range`). `font_stretch` and `oblique` exist on `FaceConfig` and render
  to CSS, but cannot currently be overridden.

## Scope

In scope:
- Make all `FaceConfig` descriptors overridable (adds `font_stretch`, `oblique`).
- Export `GeneratorConfig`'s JSON Schema via a library function and a CLI command.

Explicitly out of scope (per scoping discussion):
- New descriptor fields: `font-variation-settings`, `font-feature-settings`,
  metric overrides (`ascent-override`, `descent-override`, `line-gap-override`,
  `size-adjust`). Not requested.
- Value-level validation of `font_stretch`/`oblique` — they remain free-form
  `str | None`; CSS/the browser is the validator. (YAGNI)
- The `variable_mode` field referenced in `PLAN.md` but absent from the current
  `GeneratorConfig`. Separate gap, not addressed here.

## Design

### 1. Override allow-list derives from the model

In `GeneratorConfig.validate_overrides` (`models.py`), replace the hardcoded
`allowed_fields` set with `set(FaceConfig.model_fields)`.

- Makes all current `FaceConfig` descriptors overridable, including the
  previously-missing `font_stretch` and `oblique`.
- Self-maintaining: any future field added to `FaceConfig` becomes overridable
  automatically, so the allow-list can never drift out of sync again.
- All eight current fields are legitimately overridable, so nothing needs to be
  excluded.
- The `family|weight|style` key-format validation (must split into 3 parts) is
  unchanged.

The override application path in `grouping._apply_overrides` already does
`model_dump()` → `update(patch)` → `FaceConfig.model_validate(...)`, so the
`FaceConfig` validators run on the patched result with no further changes needed.

### 2. JSON Schema export

- New library function `config_schema() -> dict[str, Any]` returning
  `GeneratorConfig.model_json_schema()`. Lives in a small new module
  (`fontface_generator/schema.py`).
- Re-exported from `fontface_generator/__init__.py` so the future UI can
  `from fontface_generator import config_schema`.
- New Typer subcommand `schema` in `cli.py` that prints
  `json.dumps(config_schema(), indent=2)` to **stdout** (it is the command's
  actual output, unlike `generate`'s status lines which go to stderr).

Single source of truth: the CLI command calls the library function; the UI
imports the same function.

### 3. No new descriptor fields, no value validation

`font_stretch` and `oblique` stay free-form `str | None`. No new model fields.

## Data flow (unchanged shape)

UI / CLI / JSON  →  builds `GeneratorConfig` (incl. `overrides`)  →
`engine.generate()`  →  `grouping.group_faces` applies overrides  →
`rendering.render_css`. The schema export reads `GeneratorConfig`'s model
definition only; it touches no font files and has no I/O side effects.

## Testing

- Override acceptance: an override patch setting `font_stretch` (e.g. `"75%"`)
  and `oblique` is accepted and the value appears in the rendered CSS.
- Negative: an unknown override field still raises (allow-list rejects garbage).
- Round-trip: `GeneratorConfig` → `model_dump(mode="json")` → `model_validate`
  reproduces an equivalent config, covering the full override set (the UI
  contract).
- Schema: `config_schema()` returns a dict whose `properties` include the
  expected top-level keys (`input_paths`, `output_css`, `overrides`, ...); the
  CLI `schema` command emits parseable JSON.

## Risks / notes

- Deriving the allow-list from `model_fields` widens what's accepted to exactly
  the `FaceConfig` surface. This is intended. If a future `FaceConfig` field
  should *not* be overridable, that exclusion must be added deliberately at that
  time.
