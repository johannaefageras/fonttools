"""Importable engine for generating CSS @font-face rules."""

from fontface_generator.engine import generate
from fontface_generator.models import GenerationResult, GeneratorConfig
from fontface_generator.schema import config_schema

__all__ = ["generate", "config_schema", "GenerationResult", "GeneratorConfig"]
