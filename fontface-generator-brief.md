# FontFace Generator — Implementation Brief

Build a Python tool that reads font files and generates `@font-face` CSS. Defaults are extracted from font metadata; every value is overridable. This brief covers the **engine + CLI** (the first deliverable). A SvelteKit UI will be layered on later via a FastAPI wrapper, so keep the engine pure and importable.

## Scope of this task

In scope: discovery, metadata extraction, grouping, CSS rendering, format conversion, variable-font axis detection, conflict detection, and a CLI. Out of scope: the web UI, FastAPI server, and drag-and-drop upload (later phase). Do not build those now, but do not foreclose them — the engine must be callable as a library with no I/O side effects beyond reading inputs and writing the explicitly requested outputs.

## Dependencies

```
fonttools[woff]   # font parsing + woff2/woff compression (brotli extra)
pydantic>=2       # config + data models with validation
jinja2            # CSS templating
typer             # CLI
```

Use `pyproject.toml`. Python 3.11+. Pin nothing tighter than minor versions.

## Project layout

```
fontface_generator/
├── __init__.py
├── models.py          # Pydantic models: FaceMetadata, Source, FaceConfig, FamilyGroup, GeneratorConfig
├── discovery.py       # scan paths/dirs → list[Path] of font files
├── extraction.py      # Path → FaceMetadata (pure, reads font only)
├── grouping.py        # list[FaceMetadata] + GeneratorConfig → list[FamilyGroup], plus conflict report
├── conversion.py      # ttf/otf → woff2/woff (writes files, returns new paths)
├── rendering.py       # list[FamilyGroup] → CSS string (Jinja2)
├── conflicts.py       # duplicate + gap detection → list[Conflict]
├── engine.py          # orchestrates the above; the single public entrypoint
├── cli.py             # typer app, thin wrapper over engine
└── templates/
    └── fontface.css.j2
tests/
    └── ...
```

`engine.py` exposes one function, roughly:

```python
def generate(config: GeneratorConfig) -> GenerationResult: ...
```

`GenerationResult` carries the CSS string, the resolved `FamilyGroup` list, the conflict list, and any paths of files written (converted fonts). The CLI and the future API both call only this.

## Data models (`models.py`)

```python
class Source(BaseModel):
    path: Path
    format: Literal["woff2", "woff", "ttf", "otf"]

class FaceMetadata(BaseModel):
    """Raw, read from the font file. Source of all defaults."""
    family: str             # name ID 16 if present, else ID 1
    subfamily: str          # name ID 17 if present, else ID 2
    weight: int             # OS/2.usWeightClass, 1–1000 (typically 100–900)
    style: Literal["normal", "italic"]
    format: Literal["woff2", "woff", "ttf", "otf"]
    path: Path
    is_variable: bool
    axes: dict[str, tuple[float, float]] = {}   # axis tag → (min, max), from fvar

class FaceConfig(BaseModel):
    """One @font-face rule. Defaults from metadata, all fields overridable."""
    family: str
    weight: int | tuple[int, int]   # int, or (min, max) for ranged variable
    style: str
    sources: list[Source]           # multiple formats for the same face, ordered
    font_display: str = "swap"
    unicode_range: str | None = None

class FamilyGroup(BaseModel):
    family: str
    faces: list[FaceConfig]

class GeneratorConfig(BaseModel):
    input_paths: list[Path]
    output_css: Path
    base_url: str = ""              # prefix prepended to src paths in the CSS
    convert_to: list[Literal["woff2", "woff"]] = []   # empty = no conversion
    variable_mode: Literal["ranged", "expanded"] = "ranged"
    font_display: str = "swap"
    overrides: dict = {}            # keyed by (family, weight, style), see below
```

## Behavior specification

### Discovery (`discovery.py`)
- Accept files and directories. Directories scanned recursively.
- Match extensions `.ttf .otf .woff .woff2` case-insensitively.
- Return a sorted, deduplicated `list[Path]`.

### Extraction (`extraction.py`)
- Pure function `extract(path: Path) -> FaceMetadata`. Reads the font only; no writes, no prints.
- Family: prefer `name` table ID 16 (Typographic Family), fall back to ID 1.
- Subfamily: prefer ID 17, fall back to ID 2.
- Weight: `OS/2.usWeightClass`. If absent, infer from subfamily string (Thin=100 … Black=900), default 400.
- Style: italic if `OS/2.fsSelector` bit 0 set OR `head.macStyle` bit 1 set OR subfamily contains "italic"; else normal.
- Format: from file extension.
- Variable: `is_variable=True` if an `fvar` table exists; populate `axes` from its `fvar.axes` (tag → (minValue, maxValue)).
- Prefer the typographic (ID 16/17) names because RIBBI naming (ID 1/2) collapses families above 4 weights into "Family Bold" etc.

### Grouping (`grouping.py`)
- Two levels:
  1. Group by `family` → `FamilyGroup`.
  2. Within a family, collapse faces sharing `(family, weight, style)` into one `FaceConfig` with multiple `Source`s.
- Order `sources` best-first: `woff2`, `woff`, `ttf`, `otf`.
- For variable fonts:
  - `variable_mode="ranged"`: emit one `FaceConfig` per family/style with `weight=(min, max)` taken from the `wght` axis; CSS renders `font-weight: 100 900`.
  - `variable_mode="expanded"`: not required to synthesize instances — emit the ranged face but document the limitation. (Do not fake static instances.)
- Apply `overrides` last: a dict keyed by `"family|weight|style"` whose values patch matching `FaceConfig` fields. Overrides win over extracted defaults.

### Conflict detection (`conflicts.py`)
- `Conflict` is a Pydantic model: `type` (`"duplicate"` | `"gap"`), `family`, `detail` string.
- Duplicate: two source files resolve to the same `(family, weight, style)` AND the same format. (Same key, different format is normal — that is the multi-`src` case, not a conflict.)
- Gap: within a family, weights present are non-contiguous in the standard ladder (e.g. 400 and 700 present, 500/600 absent) → informational gap notice.
- Conflicts are returned, never raised. They do not block generation.

### Conversion (`conversion.py`)
- `convert(path: Path, formats: list[str], out_dir: Path) -> list[Source]`.
- Use `fontTools.ttLib.TTFont(...).save(...)` with flavor `"woff2"` / `"woff"`. woff2 needs the `brotli` extra.
- Only convert from `ttf`/`otf` sources. Skip if the target already exists in inputs. Return new `Source`s to be merged into the face before rendering.

### Rendering (`rendering.py` + template)
- Jinja2 template at `templates/fontface.css.j2`. Render `list[FamilyGroup]` → CSS string.
- `src` order matches the source order; each entry uses the correct `format("woff2")` hint.
- Prepend `base_url` to each `src` path.
- Render `weight` as a single int or a `min max` range.
- Emit `font-display`, and `unicode-range` only when set.
- No trailing whitespace; one blank line between rules; deterministic ordering (family alphabetical, then weight ascending, then normal before italic) so output is diff-stable.

### CLI (`cli.py`)
Typer app. Primary command:

```
fontface generate INPUT... 
    --output fonts.css
    --base-url ""
    --convert woff2 --convert woff      # repeatable, optional
    --variable-mode ranged|expanded
    --font-display swap
    --config path/to/config.json        # GeneratorConfig as JSON; CLI flags override file values
```

- Builds a `GeneratorConfig`, calls `engine.generate`, writes the CSS, prints a short summary (families found, faces generated, files converted) and any conflicts to stderr.
- Exit 0 always on successful generation even when conflicts exist; exit non-zero only on hard errors (no readable fonts, unwritable output).

## Constraints

- **Purity:** `extraction`, `grouping`, `conflicts`, `rendering` perform no file writes and no printing. Only `conversion`, `engine`, and `cli` touch the filesystem for output, and only at paths derived from `GeneratorConfig`.
- **Determinism:** identical inputs + config produce byte-identical CSS.
- **No network access** at runtime.
- All public functions typed. Models are the contract between layers — pass models, not loose dicts (except the `overrides` patch dict).

## Tests (`tests/`)

Use `pytest`. Provide small fixture fonts (or generate minimal ones with `fontTools` in a fixture) covering: a static family with 3+ weights, an italic, a variable font with a `wght` axis, and a duplicate-format pair. Cover:

1. Extraction reads weight/style/family correctly, including italic detection and `fvar` axes.
2. Grouping collapses multi-format faces into one `FaceConfig` with correctly ordered sources.
3. Ranged variable output produces a `font-weight: min max` rule.
4. Duplicate detection fires only on same-key-same-format; multi-format does not flag.
5. Rendering is deterministic (run twice, assert equal) and `base_url` is applied.
6. Overrides patch the intended face and win over defaults.

## Acceptance criteria

- `pip install -e .` then `fontface generate ./sample-fonts --output out.css` produces valid CSS whose fonts load in a browser.
- Running with `--convert woff2` emits the `.woff2` files and references them first in `src`.
- A folder containing a variable font yields a single ranged `@font-face` per style by default.
- Engine importable and callable headless: `from fontface_generator.engine import generate`.
