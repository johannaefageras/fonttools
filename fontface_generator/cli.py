from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated

import typer

from fontface_generator.engine import generate
from fontface_generator.models import GeneratorConfig
from fontface_generator.schema import config_schema

app = typer.Typer(no_args_is_help=True)


@app.callback()
def main() -> None:
    """Generate CSS @font-face rules from font files."""


@app.command("generate")
def generate_command(
    input_paths: Annotated[
        list[Path] | None,
        typer.Argument(
            metavar="INPUT...",
            help="Font files or directories to scan.",
        ),
    ] = None,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="CSS output path."),
    ] = None,
    base_url: Annotated[
        str | None,
        typer.Option("--base-url", help="Prefix for CSS source URLs."),
    ] = None,
    convert: Annotated[
        list[str] | None,
        typer.Option("--convert", help="Repeatable target format: woff2 or woff."),
    ] = None,
    font_display: Annotated[
        str | None,
        typer.Option("--font-display", help="CSS font-display value."),
    ] = None,
    config: Annotated[
        Path | None,
        typer.Option("--config", help="GeneratorConfig JSON file."),
    ] = None,
) -> None:
    try:
        generator_config = _build_config(
            input_paths=input_paths,
            output=output,
            base_url=base_url,
            convert=convert,
            font_display=font_display,
            config_path=config,
        )
        result = generate(generator_config)
    except Exception as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc

    face_count = sum(len(family.faces) for family in result.families)
    css_paths = set(result.css_files)
    written_font_count = len(
        [path for path in result.written_files if path not in css_paths]
    )
    typer.echo(
        (
            f"generated {face_count} faces across {len(result.families)} families; "
            f"css files: {len(result.css_files)}; font files written: {written_font_count}"
        ),
        err=True,
    )
    typer.echo(f"css (combined): {result.css_path}", err=True)
    for css_path in result.css_files:
        if css_path != result.css_path:
            typer.echo(f"css: {css_path}", err=True)
    for conflict in result.conflicts:
        typer.echo(f"{conflict.type}: {conflict.family}: {conflict.detail}", err=True)


@app.command("schema")
def schema_command() -> None:
    """Print the GeneratorConfig JSON Schema (the front-end config contract)."""
    typer.echo(json.dumps(config_schema(), indent=2))


def _build_config(
    *,
    input_paths: list[Path] | None,
    output: Path | None,
    base_url: str | None,
    convert: list[str] | None,
    font_display: str | None,
    config_path: Path | None,
) -> GeneratorConfig:
    data: dict[str, object] = {}
    if config_path is not None:
        data = json.loads(config_path.read_text(encoding="utf-8"))

    if input_paths:
        data["input_paths"] = input_paths
    if output is not None:
        data["output_css"] = output
    if base_url is not None:
        data["base_url"] = base_url
    if convert:
        data["convert_to"] = convert
    if font_display is not None:
        data["font_display"] = font_display

    return GeneratorConfig.model_validate(data)


if __name__ == "__main__":
    app()
