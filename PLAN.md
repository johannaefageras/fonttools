# FontFace Generator Implementation Plan

## Summary
Build a clean Python 3.11+ package implementing the engine and CLI described in `fontface-generator-brief.md`. The first deliverable will be a pure, importable font-face generation engine plus a Typer CLI; no web UI, FastAPI server, or runtime network behavior will be added.

Once approved, save this plan as `/Users/johfa/Downloads/fonttools/implementation-plan.md`.

## Key Decisions
- Converted `.woff` / `.woff2` files will be written beside `GeneratorConfig.output_css`.
- Tests will generate minimal fonts dynamically with `fontTools`; no committed binary font fixtures for v1.
- Overrides will be validated patches: unknown override keys, malformed override identifiers, or invalid patched values should raise a clear configuration error.
- Package scaffold will use `pyproject.toml` with `setuptools` and expose a console script named `fontface`.
- Runtime output writes are limited to explicitly requested/generated outputs: CSS file and optional converted fonts.

## Public API And Models
- Create package `fontface_generator` with one main public entrypoint:

  ```python
  from fontface_generator.engine import generate

  def generate(config: GeneratorConfig) -> GenerationResult: ...
  ```

- Define Pydantic v2 models in `models.py`:
  - `Source(path: Path, format: Literal["woff2", "woff", "ttf", "otf"])`
  - `FaceMetadata(family, subfamily, weight, style, format, path, is_variable, axes)`
  - `FaceConfig(family, weight, style, sources, font_display="swap", unicode_range=None)`
  - `FamilyGroup(family, faces)`
  - `GeneratorConfig(input_paths, output_css, base_url="", convert_to=[], variable_mode="ranged", font_display="swap", overrides={})`
  - `Conflict(type, family, detail)`
  - `GenerationResult(css, families, conflicts, written_files)`

- Keep model defaults safe by using `Field(default_factory=...)` for mutable defaults.
- Use typed public functions throughout the package.
- Treat `overrides` keys as strings in the form `"family|weight|style"`.
- Allow override values only for `FaceConfig` fields: `family`, `weight`, `style`, `sources`, `font_display`, and `unicode_range`.

## Implementation Changes
- Scaffold:
  - Add `pyproject.toml`, package files, template directory, and tests.
  - Dependencies: `fonttools[woff]`, `pydantic>=2`, `jinja2`, `typer`; dev dependency `pytest`.
  - Add CLI script entrypoint `fontface = "fontface_generator.cli:app"`.

- Discovery:
  - Accept files and directories from `GeneratorConfig.input_paths`.
  - Recursively scan directories.
  - Match `.ttf`, `.otf`, `.woff`, `.woff2` case-insensitively.
  - Return resolved, sorted, deduplicated `Path` values.
  - Ignore unsupported paths; hard failure happens later only if no readable fonts are found.

- Extraction:
  - Implement `extract(path: Path) -> FaceMetadata` using `fontTools.ttLib.TTFont`.
  - Prefer name IDs `16` and `17`; fallback to IDs `1` and `2`.
  - Read `OS/2.usWeightClass`; if unavailable, infer from subfamily names such as Thin, Light, Regular, Medium, Bold, Black; default to `400`.
  - Detect italic from `OS/2.fsSelector` bit `0`, `head.macStyle` bit `1`, or subfamily text containing `italic`.
  - Infer format from file extension.
  - Detect variable fonts via `fvar`; populate axis tag to `(minValue, maxValue)` map.
  - Keep extraction pure: no writes, no prints.

- Conflict Detection:
  - Duplicate conflict: multiple source files share the same `(family, weight, style, format)`.
  - Multi-format equivalents such as `.ttf` plus `.woff2` for the same face are valid and not conflicts.
  - Gap conflict: within a family/style, present static weights skip intermediate values in the standard ladder `100..900`.
  - Return conflicts only; do not raise for conflicts.

- Grouping:
  - Group extracted metadata by family.
  - Collapse faces with the same `(family, weight, style)` into one `FaceConfig`.
  - Sort sources best-first: `woff2`, `woff`, `ttf`, `otf`.
  - Sort output deterministically by family name, weight, then style with normal before italic.
  - For variable fonts in `ranged` mode, create one face per family/style with weight range from the `wght` axis.
  - For `expanded` mode, still emit the ranged face and do not synthesize fake static instances.
  - Apply validated overrides after defaults and conversion-derived sources are assembled.

- Conversion:
  - Implement `convert(path: Path, formats: list[str], out_dir: Path) -> list[Source]`.
  - Only convert `.ttf` and `.otf`.
  - Use `TTFont(path).save(target_path)` with `font.flavor = "woff2"` or `"woff"`.
  - Write converted files into `config.output_css.parent`.
  - Skip generating a target format if an equivalent source format already exists for that same face.
  - Return generated `Source` entries and include converted paths in `GenerationResult.written_files`.

- Rendering:
  - Use `fontface_generator/templates/fontface.css.j2`.
  - Render one `@font-face` rule per `FaceConfig`.
  - Render `font-family`, ordered `src`, `font-weight`, `font-style`, `font-display`, and optional `unicode-range`.
  - Render ranged weights as `font-weight: min max;`.
  - Prepend `base_url` to each source path in CSS.
  - Use source file names for converted files written beside the CSS; for original files, render a deterministic path string relative to the CSS directory when possible, otherwise the path string.
  - Ensure byte-stable output: no trailing whitespace and one blank line between rules.

- Engine:
  - `generate(config)` orchestrates discovery, extraction, conflict detection, conversion, grouping, rendering, and CSS writing.
  - Create `output_css.parent` when needed.
  - Raise clear hard errors for no readable fonts, invalid config, failed conversion, or unwritable output.
  - Return `GenerationResult` containing the CSS string, resolved families, conflicts, and written files.

- CLI:
  - Implement `fontface generate INPUT... --output fonts.css`.
  - Support flags:
    - `--base-url`
    - repeated `--convert woff2`
    - repeated `--convert woff`
    - `--variable-mode ranged|expanded`
    - `--font-display`
    - `--config path/to/config.json`
  - Load optional JSON config as `GeneratorConfig`.
  - CLI flags override config-file values.
  - Print summary to stderr: families found, faces generated, CSS path, converted file count.
  - Print conflicts to stderr.
  - Exit `0` when generation succeeds, even with conflicts.
  - Exit non-zero only on hard errors.

## Test Plan
- Use `pytest`.
- Generate minimal test fonts with `fontTools` fixtures for:
  - static family with at least three weights
  - italic style
  - variable font with `wght` axis
  - duplicate-format pair
  - same face in multiple formats

- Cover:
  - discovery recursion, extension matching, sorting, and deduplication
  - extraction of family, subfamily, weight, style, format, variable flag, and axes
  - fallback weight inference when `OS/2.usWeightClass` is absent
  - italic detection from metadata and subfamily name
  - grouping collapse of multi-format sources
  - source format ordering
  - duplicate conflict only for same key and same format
  - gap conflict for skipped standard ladder weights
  - ranged variable CSS output
  - deterministic rendering across repeated runs
  - `base_url` application
  - validated override success and failure cases
  - conversion output path and source ordering
  - CLI smoke test using Typer’s test runner or subprocess

## Acceptance Criteria
- `pip install -e .` succeeds.
- `fontface generate ./sample-fonts --output out.css` writes valid CSS.
- `fontface generate ./sample-fonts --output out.css --convert woff2` writes `.woff2` files beside `out.css` and references them first.
- A variable font produces one ranged `@font-face` rule per style by default.
- `from fontface_generator.engine import generate` works in a headless Python process.
- Tests pass with `pytest`.
