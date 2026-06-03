from __future__ import annotations

import os
from pathlib import Path

from jinja2 import Environment, PackageLoader, select_autoescape

from fontface_generator.models import FamilyGroup, Source

FORMAT_HINTS = {
    "woff2": "woff2",
    "woff": "woff",
    "ttf": "truetype",
    "otf": "opentype",
}


def render_css(families: list[FamilyGroup], base_url: str = "", output_dir: Path | None = None) -> str:
    env = Environment(
        loader=PackageLoader("fontface_generator", "templates"),
        autoescape=select_autoescape(default=False),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    template = env.get_template("fontface.css.j2")
    css = template.render(
        families=families,
        render_sources=lambda sources: _render_sources(sources, base_url, output_dir),
        render_weight=_render_weight,
    )
    return css.rstrip() + "\n"


def _render_weight(weight: int | tuple[int, int]) -> str:
    if isinstance(weight, int):
        return str(weight)
    return f"{weight[0]} {weight[1]}"


def _source_entry(source: Source, base_url: str, output_dir: Path | None) -> str:
    url = _source_url(source.path, base_url, output_dir)
    return f"url('{url}') format('{FORMAT_HINTS[source.format]}')"


def _render_sources(sources: list[Source], base_url: str, output_dir: Path | None) -> str:
    lines = ["  src:"]
    for index, source in enumerate(sources):
        suffix = ";" if index == len(sources) - 1 else ","
        lines.append(f"    {_source_entry(source, base_url, output_dir)}{suffix}")
    return "\n".join(lines)


def _source_url(path: Path, base_url: str, output_dir: Path | None) -> str:
    source_path = Path(path)
    if output_dir is not None:
        rendered = os.path.relpath(source_path.resolve(), output_dir.resolve()).replace(
            os.sep, "/"
        )
    else:
        rendered = source_path.as_posix()

    if not base_url:
        return rendered
    return f"{base_url.rstrip('/')}/{rendered.lstrip('/')}"
