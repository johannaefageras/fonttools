"""Expose the configuration contract for front-ends (CLI, JSON, future UI)."""

from __future__ import annotations

from typing import Any

from fontface_generator.models import GeneratorConfig


def config_schema() -> dict[str, Any]:
    """Return the JSON Schema for ``GeneratorConfig``.

    A future UI renders forms against this; it is the single machine-readable
    description of every configurable knob the engine accepts.
    """
    return GeneratorConfig.model_json_schema()
