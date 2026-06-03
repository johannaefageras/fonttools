from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from typer.testing import CliRunner

from fontface_generator.cli import app
from fontface_generator.conflicts import detect_conflicts
from fontface_generator.discovery import discover
from fontface_generator.engine import generate
from fontface_generator.extraction import extract
from fontface_generator.grouping import group_faces
from fontface_generator.models import GeneratorConfig, Source
from fontface_generator.rendering import render_css


def make_font(
    path: Path,
    *,
    family: str = "Test Sans",
    subfamily: str = "Regular",
    weight: int = 400,
    italic: bool = False,
    variable: bool = False,
    include_os2_weight: bool = True,
    axes: list[tuple[str, float, float, float]] | None = None,
    width_class: int = 5,
) -> Path:
    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder([".notdef", "space"])
    builder.setupCharacterMap({32: "space"})
    pen = TTGlyphPen(None)
    glyph = pen.glyph()
    builder.setupGlyf({".notdef": glyph, "space": glyph})
    builder.setupHorizontalMetrics({".notdef": (500, 0), "space": (500, 0)})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable(
        {
            "familyName": family,
            "styleName": subfamily,
            "typographicFamily": family,
            "typographicSubfamily": subfamily,
            "fullName": f"{family} {subfamily}",
            "psName": f"{family.replace(' ', '')}-{subfamily.replace(' ', '')}",
        }
    )
    builder.setupOS2(
        sTypoAscender=800,
        sTypoDescender=-200,
        usWinAscent=800,
        usWinDescent=200,
        usWeightClass=weight,
        usWidthClass=width_class,
        fsSelection=0x01 if italic else 0x40,
    )
    if not include_os2_weight:
        del builder.font["OS/2"]
    builder.setupPost()
    builder.setupMaxp()
    if variable:
        axis_defs = axes or [("wght", 100.0, float(weight), 900.0)]
        builder.setupFvar(
            [(tag, mn, df, mx, tag.capitalize()) for tag, mn, df, mx in axis_defs],
            [
                {
                    "location": {tag: df for tag, _mn, df, _mx in axis_defs},
                    "stylename": subfamily,
                }
            ],
        )
    builder.save(path)
    return path


def make_woff(path: Path, target: Path) -> Path:
    font = TTFont(path)
    try:
        font.flavor = target.suffix.lower().lstrip(".")
        font.save(target)
    finally:
        font.close()
    return target


def test_discovery_recurses_sorts_and_deduplicates(tmp_path: Path) -> None:
    nested = tmp_path / "nested"
    nested.mkdir()
    regular = make_font(nested / "Regular.TTF")
    make_font(tmp_path / "ignored.ttf.bak")

    assert discover([tmp_path, regular]) == [regular.resolve()]


def test_extraction_reads_metadata_and_variable_axes(tmp_path: Path) -> None:
    italic = make_font(
        tmp_path / "italic.ttf",
        subfamily="Bold Italic",
        weight=700,
        italic=True,
    )
    variable = make_font(tmp_path / "variable.ttf", variable=True)

    italic_meta = extract(italic)
    variable_meta = extract(variable)

    assert italic_meta.family == "Test Sans"
    assert italic_meta.subfamily == "Bold Italic"
    assert italic_meta.weight == 700
    assert italic_meta.style == "italic"
    assert italic_meta.format == "ttf"
    assert variable_meta.is_variable is True
    assert variable_meta.axes["wght"] == (100.0, 900.0)


def test_extraction_infers_weight_when_os2_weight_missing(tmp_path: Path) -> None:
    path = make_font(
        tmp_path / "medium.ttf",
        subfamily="Medium",
        include_os2_weight=False,
    )

    assert extract(path).weight == 500


def test_filename_weight_takes_precedence_over_font_metadata(tmp_path: Path) -> None:
    thin = make_font(
        tmp_path / "DMSans-Thin.ttf",
        subfamily="ExtraLight",
        weight=250,
    )
    extra_light = make_font(
        tmp_path / "DMSans-ExtraLight.ttf",
        subfamily="ExtraLight",
        weight=250,
    )
    extra_black = make_font(
        tmp_path / "Family_ExtraBlack.ttf",
        subfamily="Black",
        weight=900,
    )
    hairline = make_font(
        tmp_path / "FamilyHairline.ttf",
        subfamily="Regular",
        weight=400,
    )

    assert extract(thin).weight == 100
    assert extract(extra_light).weight == 200
    assert extract(extra_black).weight == 950
    assert extract(hairline).weight == 50


def test_weight_token_ignores_family_name(tmp_path: Path) -> None:
    # The family name embeds a weight word ("Light"). It must not leak into the
    # filename-derived weight; the real weight comes from OS/2 / "Regular".
    font = make_font(
        tmp_path / "LightHouse-Regular.ttf",
        family="LightHouse",
        subfamily="Regular",
        weight=400,
    )

    assert extract(font).weight == 400


def test_overrides_apply_across_multiple_families(tmp_path: Path) -> None:
    first = make_font(tmp_path / "TestSans-Regular.ttf", family="Test Sans")
    second = make_font(tmp_path / "Inter-Regular.ttf", family="Inter")
    output = tmp_path / "generated" / "fonts.css"
    config = GeneratorConfig(
        input_paths=[first, second],
        output_css=output,
        overrides={"Test Sans|400|normal": {"font_display": "optional"}},
    )

    result = generate(config)

    test_sans_css = (output.parent / "test-sans" / "fonts.css").read_text(encoding="utf-8")
    inter_css = (output.parent / "inter" / "fonts.css").read_text(encoding="utf-8")
    assert "font-display: optional;" in test_sans_css
    assert "font-display: swap;" in inter_css


def test_unmatched_override_still_raises(tmp_path: Path) -> None:
    font = make_font(tmp_path / "regular.ttf")
    config = GeneratorConfig(
        input_paths=[font],
        output_css=tmp_path / "fonts.css",
        overrides={"Nope|400|normal": {"font_display": "optional"}},
    )

    with pytest.raises(ValueError):
        generate(config)


def test_grouping_collapses_multiformat_sources_in_order(tmp_path: Path) -> None:
    ttf = make_font(tmp_path / "regular.ttf", weight=400)
    woff2 = make_woff(ttf, tmp_path / "regular.woff2")
    config = GeneratorConfig(input_paths=[tmp_path], output_css=tmp_path / "fonts.css")

    group = group_faces([extract(ttf), extract(woff2)], config)[0]

    assert len(group.faces) == 1
    assert [source.format for source in group.faces[0].sources] == ["woff2", "ttf"]


def test_duplicate_conflict_only_same_key_same_format(tmp_path: Path) -> None:
    first = make_font(tmp_path / "regular-a.ttf", weight=400)
    second = make_font(tmp_path / "regular-b.ttf", weight=400)
    woff2 = make_woff(first, tmp_path / "regular-a.woff2")

    conflicts = detect_conflicts([extract(first), extract(second), extract(woff2)])

    assert [conflict.type for conflict in conflicts] == ["duplicate"]


def test_gap_conflict_for_skipped_standard_weights(tmp_path: Path) -> None:
    regular = make_font(tmp_path / "regular.ttf", weight=400)
    bold = make_font(tmp_path / "bold.ttf", subfamily="Bold", weight=700)

    conflicts = detect_conflicts([extract(regular), extract(bold)])

    assert conflicts[0].type == "gap"
    assert "500" in conflicts[0].detail
    assert "600" in conflicts[0].detail


def test_gap_detection_accounts_for_nonstandard_top_weight(tmp_path: Path) -> None:
    thin = make_font(tmp_path / "Thin.ttf", subfamily="Thin", weight=100)
    extra_black = make_font(tmp_path / "ExtraBlack.ttf", subfamily="ExtraBlack", weight=950)

    conflicts = detect_conflicts([extract(thin), extract(extra_black)])
    gaps = [conflict for conflict in conflicts if conflict.type == "gap"]

    # 950 is not on the standard ladder, but it must still anchor the range so
    # the missing intermediate standard weights are reported.
    assert gaps, "expected a gap conflict spanning up to the 950 weight"
    assert "950" in gaps[0].detail
    assert "500" in gaps[0].detail
    assert "900" in gaps[0].detail


def test_same_basename_sources_do_not_collide(tmp_path: Path) -> None:
    first_dir = tmp_path / "a"
    second_dir = tmp_path / "b"
    first_dir.mkdir()
    second_dir.mkdir()
    make_font(first_dir / "Font.ttf", subfamily="Regular", weight=400)
    make_font(second_dir / "Font.ttf", subfamily="Bold", weight=700)
    output = tmp_path / "out" / "fonts.css"

    result = generate(GeneratorConfig(input_paths=[tmp_path], output_css=output))

    font_dir = output.parent / "test-sans" / "fonts"
    written = sorted(font_dir.glob("*.ttf"))
    # Both distinct sources are preserved (not overwritten), with the right weights.
    assert len(written) == 2
    weights = sorted(int(TTFont(path)["OS/2"].usWeightClass) for path in written)
    assert weights == [400, 700]
    # The two faces reference two distinct files in the combined CSS.
    referenced = re.findall(r"url\('([^']+\.ttf)'\)", result.css)
    assert len(set(referenced)) == 2


def test_rendering_is_deterministic_and_applies_base_url(tmp_path: Path) -> None:
    font = make_font(tmp_path / "regular.ttf")
    config = GeneratorConfig(input_paths=[font], output_css=tmp_path / "fonts.css")
    families = group_faces([extract(font)], config)

    first = render_css(families, base_url="/assets", output_dir=tmp_path)
    second = render_css(families, base_url="/assets", output_dir=tmp_path)

    assert first == second
    assert "url('/assets/regular.ttf') format('truetype')" in first
    assert first.endswith("\n")


def test_ranged_variable_css_output(tmp_path: Path) -> None:
    variable = make_font(tmp_path / "variable.ttf", variable=True)
    output = tmp_path / "fonts.css"

    result = generate(GeneratorConfig(input_paths=[variable], output_css=output))

    assert "font-weight: 100 900;" in result.css
    # The combined stylesheet is written at the path the user requested.
    assert result.css_path == output.resolve()
    assert result.css_path.read_text(encoding="utf-8") == result.css
    # The per-family bundle is still written, and is referenced from the root.
    assert (tmp_path / "test-sans" / "fonts.css").exists()
    assert "url('test-sans/fonts/variable.ttf')" in result.css


def test_variable_wdth_and_slnt_surface_as_descriptors(tmp_path: Path) -> None:
    font = make_font(
        tmp_path / "flex.ttf",
        variable=True,
        axes=[
            ("wght", 100.0, 400.0, 900.0),
            ("wdth", 75.0, 100.0, 125.0),
            # OpenType slnt is counter-clockwise: -10..0 is a forward (italic) lean.
            ("slnt", -10.0, 0.0, 0.0),
        ],
    )

    result = generate(GeneratorConfig(input_paths=[font], output_css=tmp_path / "fonts.css"))

    assert "font-weight: 100 900;" in result.css
    assert "font-stretch: 75% 125%;" in result.css
    # -10..0 negates and reorders to a CSS clockwise 0..10 degree range.
    assert "font-style: oblique 0deg 10deg;" in result.css


def test_static_width_class_surfaces_font_stretch(tmp_path: Path) -> None:
    condensed = make_font(tmp_path / "condensed.ttf", width_class=3)

    result = generate(
        GeneratorConfig(input_paths=[condensed], output_css=tmp_path / "fonts.css")
    )

    assert "font-stretch: 75%;" in result.css


def test_width_variants_under_one_family_stay_separate(tmp_path: Path) -> None:
    make_font(
        tmp_path / "Acme-Condensed.ttf",
        family="Acme",
        subfamily="Condensed",
        width_class=3,
    )
    make_font(
        tmp_path / "Acme-Expanded.ttf",
        family="Acme",
        subfamily="Expanded",
        width_class=7,
    )
    output = tmp_path / "out" / "fonts.css"

    result = generate(GeneratorConfig(input_paths=[tmp_path], output_css=output))

    acme = next(group for group in result.families if group.family == "Acme")
    # Same family/weight/style but different widths must not collapse or drop one.
    assert len(acme.faces) == 2
    assert sorted(face.font_stretch for face in acme.faces) == ["125%", "75%"]
    assert all(len(face.sources) == 1 for face in acme.faces)
    bundle = output.parent / "acme" / "fonts"
    assert (bundle / "Acme-Condensed.ttf").exists()
    assert (bundle / "Acme-Expanded.ttf").exists()
    assert result.css.count("@font-face") == 2


def test_normal_width_class_omits_font_stretch(tmp_path: Path) -> None:
    regular = make_font(tmp_path / "regular.ttf", width_class=5)

    result = generate(
        GeneratorConfig(input_paths=[regular], output_css=tmp_path / "fonts.css")
    )

    # Normal width is the default; emitting it would just be clutter.
    assert "font-stretch" not in result.css


def test_ital_and_opsz_axes_are_not_surfaced(tmp_path: Path) -> None:
    font = make_font(
        tmp_path / "v.ttf",
        variable=True,
        axes=[
            ("wght", 100.0, 400.0, 900.0),
            ("ital", 0.0, 0.0, 1.0),
            ("opsz", 8.0, 14.0, 144.0),
        ],
    )

    result = generate(GeneratorConfig(input_paths=[font], output_css=tmp_path / "fonts.css"))

    assert "opsz" not in result.css
    assert "font-stretch" not in result.css
    # ital must not be promoted to oblique; static detection keeps it upright.
    assert "oblique" not in result.css
    assert "font-style: normal;" in result.css


def test_overrides_patch_matching_face_and_validate_failures(tmp_path: Path) -> None:
    font = make_font(tmp_path / "regular.ttf")
    config = GeneratorConfig(
        input_paths=[font],
        output_css=tmp_path / "fonts.css",
        overrides={"Test Sans|400|normal": {"font_display": "optional"}},
    )

    result = generate(config)

    assert "font-display: optional;" in result.css
    with pytest.raises(ValueError):
        GeneratorConfig(
            input_paths=[font],
            output_css=tmp_path / "fonts.css",
            overrides={"bad": {"font_display": "swap"}},
        )
    with pytest.raises(ValueError):
        GeneratorConfig(
            input_paths=[font],
            output_css=tmp_path / "fonts.css",
            overrides={"Test Sans|400|normal": {"unknown": "swap"}},
        )


def test_font_stretch_and_oblique_are_overridable(tmp_path: Path) -> None:
    # A normal-width static face emits no font-stretch and a plain font-style by
    # default; overrides must be able to set both descriptors explicitly.
    font = make_font(tmp_path / "regular.ttf", width_class=5)
    config = GeneratorConfig(
        input_paths=[font],
        output_css=tmp_path / "fonts.css",
        overrides={
            "Test Sans|400|normal": {"font_stretch": "75%", "oblique": "14deg"}
        },
    )

    result = generate(config)

    assert "font-stretch: 75%;" in result.css
    assert "font-style: oblique 14deg;" in result.css


def test_conversion_writes_woff2_and_orders_source_first(tmp_path: Path) -> None:
    font = make_font(tmp_path / "regular.ttf")
    output = tmp_path / "out" / "fonts.css"

    result = generate(
        GeneratorConfig(input_paths=[font], output_css=output, convert_to=["woff2"])
    )

    font_dir = output.parent / "test-sans" / "fonts"
    assert (font_dir / "regular.woff2").exists()
    assert (font_dir / "regular.ttf").exists()
    # Combined stylesheet at the requested path: woff2 before ttf, URLs relative to root.
    assert "    url('test-sans/fonts/regular.woff2') format('woff2'),\n    url('test-sans/fonts/regular.ttf') format('truetype');" in result.css
    # Per-family stylesheet keeps URLs relative to its own folder.
    per_family = (output.parent / "test-sans" / "fonts.css").read_text(encoding="utf-8")
    assert "    url('fonts/regular.woff2') format('woff2'),\n    url('fonts/regular.ttf') format('truetype');" in per_family


def test_woff_sources_are_copied_into_bundle(tmp_path: Path) -> None:
    source_dir = tmp_path / "src"
    source_dir.mkdir()
    ttf = make_font(source_dir / "Regular.ttf")
    woff2 = make_woff(ttf, source_dir / "Regular.woff2")
    output = tmp_path / "out" / "fonts.css"

    result = generate(GeneratorConfig(input_paths=[woff2], output_css=output))

    bundle = output.parent / "test-sans" / "fonts"
    assert (bundle / "Regular.woff2").exists()
    assert "url('test-sans/fonts/Regular.woff2')" in result.css
    # A self-contained bundle never points outside itself.
    assert "../" not in result.css
    per_family = (output.parent / "test-sans" / "fonts.css").read_text(encoding="utf-8")
    assert "url('fonts/Regular.woff2')" in per_family
    assert "../" not in per_family


def test_original_ttf_is_copied_next_to_css_without_conversion(tmp_path: Path) -> None:
    font = make_font(tmp_path / "regular.ttf")
    output = tmp_path / "out" / "fonts.css"

    result = generate(GeneratorConfig(input_paths=[font], output_css=output))

    assert (output.parent / "test-sans" / "fonts" / "regular.ttf").exists()
    assert result.css_path == output.resolve()
    assert "url('test-sans/fonts/regular.ttf') format('truetype')" in result.css


def test_multiple_families_write_separate_family_folders(tmp_path: Path) -> None:
    first = make_font(tmp_path / "TestSans-Regular.ttf", family="Test Sans")
    second = make_font(tmp_path / "Inter-Regular.ttf", family="Inter")
    output = tmp_path / "generated" / "fonts.css"

    result = generate(
        GeneratorConfig(input_paths=[first, second], output_css=output, convert_to=["woff2"])
    )

    test_sans_css = output.parent / "test-sans" / "fonts.css"
    inter_css = output.parent / "inter" / "fonts.css"
    assert test_sans_css.exists()
    assert inter_css.exists()
    assert (output.parent / "test-sans" / "fonts" / "TestSans-Regular.ttf").exists()
    assert (output.parent / "inter" / "fonts" / "Inter-Regular.ttf").exists()
    assert (output.parent / "test-sans" / "fonts" / "TestSans-Regular.woff2").exists()
    assert (output.parent / "inter" / "fonts" / "Inter-Regular.woff2").exists()
    assert "font-family: 'Test Sans'" in test_sans_css.read_text(encoding="utf-8")
    assert "font-family: 'Inter'" in inter_css.read_text(encoding="utf-8")
    # The combined stylesheet is written at the requested path alongside the
    # per-family bundles, and lists every family with root-relative URLs.
    assert result.css_path == output.resolve()
    assert result.css_files == sorted(
        [output.resolve(), test_sans_css.resolve(), inter_css.resolve()],
        key=lambda item: str(item),
    )
    combined = output.read_text(encoding="utf-8")
    assert "url('test-sans/fonts/TestSans-Regular.woff2')" in combined
    assert "url('inter/fonts/Inter-Regular.woff2')" in combined


def test_config_schema_describes_generator_config() -> None:
    from fontface_generator import config_schema

    schema = config_schema()

    assert isinstance(schema, dict)
    properties = schema["properties"]
    for field in ("input_paths", "output_css", "overrides", "convert_to"):
        assert field in properties


def test_generator_config_round_trips_through_json(tmp_path: Path) -> None:
    # The UI contract: a config carrying the full override surface survives a
    # JSON dump/load round-trip unchanged.
    config = GeneratorConfig(
        input_paths=[tmp_path / "a.ttf"],
        output_css=tmp_path / "fonts.css",
        base_url="/assets",
        convert_to=["woff2"],
        font_display="optional",
        overrides={
            "Test Sans|400|normal": {
                "family": "Renamed",
                "weight": 500,
                "style": "italic",
                "font_display": "block",
                "unicode_range": "U+0000-00FF",
                "font_stretch": "75%",
                "oblique": "14deg",
            }
        },
    )

    dumped = json.dumps(config.model_dump(mode="json"))
    restored = GeneratorConfig.model_validate(json.loads(dumped))

    assert restored == config


def test_cli_schema_emits_valid_json() -> None:
    runner = CliRunner()

    result = runner.invoke(app, ["schema"])

    assert result.exit_code == 0, result.output
    schema = json.loads(result.stdout)
    assert "overrides" in schema["properties"]


def test_cli_smoke(tmp_path: Path) -> None:
    font = make_font(tmp_path / "regular.ttf")
    output = tmp_path / "fonts.css"
    runner = CliRunner()

    result = runner.invoke(app, ["generate", str(font), "--output", str(output)])

    assert result.exit_code == 0, result.output
    assert (tmp_path / "test-sans" / "fonts.css").exists()
    assert "generated 1 faces" in result.output
    assert "test-sans/fonts.css" in result.output


def test_additional_sources_are_model_instances(tmp_path: Path) -> None:
    font = make_font(tmp_path / "regular.ttf")
    config = GeneratorConfig(input_paths=[font], output_css=tmp_path / "fonts.css")
    families = group_faces(
        [extract(font)],
        config,
        additional_sources={font.resolve(): [Source(path=tmp_path / "x.woff", format="woff")]},
    )

    assert [source.format for source in families[0].faces[0].sources] == ["woff", "ttf"]
