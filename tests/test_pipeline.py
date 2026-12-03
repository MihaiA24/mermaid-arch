from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

import pytest
from playwright.sync_api import Error as PlaywrightError

from mermaid_arch.browser import BrowserSession
from mermaid_arch.mermaid import render_mermaid
from mermaid_arch.models import Engine, RenderOptions, Source
from mermaid_arch.pele import pele_dark, render_pele
from mermaid_arch.pipeline import render_source
from mermaid_arch.viewer import build_html


class CrashedChromium:
    """Stands in for a BrowserSession whose Chromium dies on every use."""

    def __getattr__(self, name: str):
        def crash(*args, **kwargs):
            raise PlaywrightError("Target page, context or browser has been closed\nCall log:")

        return crash


def test_browser_failure_fails_the_source_and_keeps_previous_outputs(tmp_path: Path) -> None:
    source = tmp_path / "diagram.d2"
    source.write_text("a -> b")
    targets = {"svg": tmp_path / "diagram.svg", "png": tmp_path / "diagram.png"}
    for target in targets.values():
        target.write_bytes(b"previous")
    result = render_source(Source(source), targets, RenderOptions(), CrashedChromium())
    assert [(d.code, d.message) for d in result.diagnostics] == [
        (
            "browser/failed",
            "Chromium failed while rendering: Target page, context or browser has been closed",
        )
    ]
    assert result.outputs == ()
    assert [target.read_bytes() for target in targets.values()] == [b"previous", b"previous"]


def test_diagnostic_lines_count_from_the_source_line(tmp_path: Path) -> None:
    source = Source(tmp_path / "notes.md", Engine.D2, "a -> b\nc ->\n", line=10, block=2)
    with BrowserSession() as session:
        result = render_source(source, {}, RenderOptions(), session)
    assert [(d.code, d.line) for d in result.diagnostics] == [("d2/compile", 11)]
    assert result.to_json()["block"] == 2


@pytest.mark.browser
def test_mermaid_svg_ids_follow_output_names_and_fonts_are_reported(
    browser_session, tmp_path: Path
) -> None:
    ids = []
    for name in ("first.mmd", "Second Draft.mmd"):
        path = tmp_path / name
        path.write_text("flowchart TB\n a --> b")
        target = path.with_suffix(".svg")
        result = render_source(Source(path), {"svg": target}, RenderOptions(), browser_session)
        assert result.ok, result.diagnostics
        assert result.to_json()["fonts"]
        ids.append(ET.parse(target).getroot().get("id"))
    assert ids == ["mermaid-arch-first", "mermaid-arch-second-draft"]


@pytest.mark.browser
@pytest.mark.parametrize(
    "options",
    [
        RenderOptions(preset="archify", dark_theme="forest", renderer="mermaid"),
        RenderOptions(mermaid_config={"theme": "base"}, dark_theme="forest", renderer="mermaid"),
    ],
)
def test_html_renders_mermaid_once_when_the_theme_is_pinned(
    browser_session, tmp_path: Path, options: RenderOptions
) -> None:
    text = "flowchart TB\n a --> b"
    source = Source(tmp_path / "diagram.mmd", text=text)
    targets = {"svg": tmp_path / "diagram.svg", "html": tmp_path / "diagram.html"}
    with patch("mermaid_arch.pipeline.render_mermaid", wraps=render_mermaid) as render:
        result = render_source(source, targets, options, browser_session)

    assert result.ok, result.diagnostics
    assert render.call_count == 1
    expected = build_html(
        title="diagram",
        engine=Engine.MERMAID,
        source=text,
        light_svg=targets["svg"].read_text(),
        dark_svg=None,
    )
    assert targets["html"].read_bytes() == expected.encode()


@pytest.mark.browser
@pytest.mark.parametrize("preset", [None, "archify"])
def test_html_renders_pele_once_and_darkens_it_without_a_preset(
    browser_session, tmp_path: Path, preset: str | None
) -> None:
    text = "flowchart TB\n a --> b"
    source = Source(tmp_path / "diagram.mmd", text=text)
    targets = {"svg": tmp_path / "diagram.svg", "html": tmp_path / "diagram.html"}
    with patch("mermaid_arch.pipeline.render_pele", wraps=render_pele) as render:
        result = render_source(source, targets, RenderOptions(preset=preset), browser_session)

    assert result.ok, result.diagnostics
    assert render.call_count == 1
    light = targets["svg"].read_text()
    expected = build_html(
        title="diagram",
        engine=Engine.MERMAID,
        source=text,
        light_svg=light,
        # With a preset, the preset's own dark rules darken the one variant.
        dark_svg=None if preset else pele_dark(light, "mermaid-arch-diagram"),
    )
    assert targets["html"].read_bytes() == expected.encode()


@pytest.mark.browser
@pytest.mark.parametrize(
    ("preset", "scheme", "fills"),
    [
        (None, "light", ["rgb(243, 243, 243)", "rgb(28, 27, 26)"]),
        (None, "dark", ["rgb(28, 27, 26)", "rgb(243, 243, 243)"]),
        # The preset's dark mode follows the reader, so the theme button leaves the diagram.
        ("archify", "light", ["rgb(239, 246, 255)", "rgb(239, 246, 255)"]),
        ("archify", "dark", ["rgb(28, 45, 70)", "rgb(28, 45, 70)"]),
    ],
)
def test_viewer_theme_button_switches_the_pele_palette(
    browser_session, tmp_path: Path, preset: str | None, scheme: str, fills: list[str]
) -> None:
    source = Source(tmp_path / "diagram.mmd", text="flowchart TB\n a --> b\n class a app")
    target = tmp_path / "diagram.html"
    assert render_source(source, {"html": target}, RenderOptions(preset=preset), browser_session).ok
    with browser_session.page({"/": target.read_text()}, color_scheme=scheme) as page:
        node = page.locator("#drawing > svg .pele-node[data-id='a'] > :first-child")
        before = node.evaluate("shape => getComputedStyle(shape).fill")
        page.locator("#theme").click()
        assert [before, node.evaluate("shape => getComputedStyle(shape).fill")] == fills


@pytest.mark.browser
def test_pele_outputs_verify_whatever_rendered_between(
    browser_session, icons, tmp_path: Path
) -> None:
    text = (
        "flowchart LR\n %% legend: app Service\n"
        ' a@{ icon: "test:account", label: "A" } --> b[B]\n class b app'
    )
    source = Source(tmp_path / "diagram.mmd", text=text)
    targets = {fmt: tmp_path / f"diagram.{fmt}" for fmt in ("svg", "png", "pdf", "html")}
    options = RenderOptions(preset="archify")
    assert render_source(source, targets, options, browser_session).ok
    other = Source(tmp_path / "other.mmd", text="%% renderer: mermaid\nsequenceDiagram\n A->>B: hi")
    assert render_source(other, {}, RenderOptions(), browser_session).ok
    result = render_source(source, targets, options, browser_session, verify=True)
    assert [d.message for d in result.diagnostics] == []
