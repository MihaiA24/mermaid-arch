from __future__ import annotations

import base64
import io
import json
import re
from pathlib import Path
from string import ascii_lowercase
from struct import error as StructError

import pytest
from fontTools import subset
from fontTools.ttLib import TTFont
from test_rendering import _font

from mermaid_arch.cli import main
from mermaid_arch.mermaid import render_mermaid


@pytest.mark.browser
@pytest.mark.parametrize(
    ("html_labels", "state"),
    [
        (True, None),
        (False, None),
        (True, "color"),
        (True, "edge-display"),
        (True, "dark"),
        (False, "hover"),
        (True, "light-reset"),
        (False, "light-reset"),
        (True, "dark-reveal"),
        (False, "dark-reveal"),
        (True, "dark-variable-reveal"),
        (False, "dark-variable-reveal"),
        (True, "dark-face"),
        (False, "dark-face"),
    ],
)
def test_embedded_font_covers_transformed_labels(
    browser_session, tmp_path: Path, html_labels: bool, state: str | None
) -> None:
    path = _font(tmp_path / "both-cases.ttf")
    with TTFont(path) as font:
        for table in font["cmap"].tables:
            table.cmap.update({ord(c.upper()): table.cmap[ord(c)] for c in ascii_lowercase})
            table.cmap[ord("ß")] = table.cmap[ord("s")]
        font.save(path)

    label = ".nodeLabel" if html_labels else "text"
    node = ".node:hover" if state == "hover" else ".node"
    css = f"{node} {label} {{ text-transform: uppercase; user-select: none; }}"
    graph = "flowchart LR\n a[straße]"
    expected = set(map(ord, "straßeSTRASSE"))
    if state == "dark":
        css = "@media (prefers-color-scheme: dark) { " + css + " }"
    elif state == "light-reset":
        css += (
            f"@media (prefers-color-scheme: light) {{ .node {label} {{ text-transform: none; }} }}"
        )
    elif state in ("dark-reveal", "dark-variable-reveal", "dark-face"):
        graph += "\n b[xyz]:::night"
        hidden, revealed = "none", "display: inline;"
        if state == "dark-variable-reveal":
            hidden, revealed = "var(--night, none)", "--night: inline;"
        css += (
            f".node.night {{ display: {hidden}; }} "
            f"@media (prefers-color-scheme: dark) {{ .node.night {{ {revealed} }} }}"
        )
        if state == "dark-face":
            css += f".node:not(.night) {label} {{ font-family: sans-serif; }}"
        expected.update(map(ord, "xyzXYZ"))
    elif state == "color":
        css += "@media (prefers-color-scheme: dark) { .node { fill: black; } }"
    elif state == "edge-display":
        graph += "\n a --> a"
        css += "@media (prefers-color-scheme: dark) { .flowchart-link { display: none; } }"
    result = render_mermaid(
        browser_session,
        graph,
        config={"fontFamily": '"Test & Face"', "htmlLabels": html_labels, "themeCSS": css},
        font_files=[path, _font(tmp_path / "unused-italic.ttf", italic=True)],
    )

    if state == "dark-face":
        assert "Test & Face" in result.fonts
    else:
        assert result.fonts == ("Test & Face",)
    [diagnostic] = result.warnings
    assert diagnostic.code == "mermaid/font-unused"
    assert "unused-italic.ttf" in diagnostic.message
    [encoded] = re.findall(r"data:font/woff2;base64,([A-Za-z0-9+/=]+)", result.svg)
    with TTFont(io.BytesIO(base64.b64decode(encoded))) as embedded:
        cmap = embedded.getBestCmap()
    assert expected <= cmap.keys()
    if state not in ("dark", "hover", "light-reset"):
        assert cmap.keys() == expected


@pytest.mark.browser
def test_font_subset_failure_does_not_stop_a_batch(
    in_own_thread, tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    font = _font(tmp_path / "broken-subset.ttf")
    unused = _font(tmp_path / "unused.ttf", "Unused Face")
    broken = tmp_path / "broken.mmd"
    later = tmp_path / "later.mmd"
    broken.write_text(
        "---\nconfig:\n  fontFamily: '\"Test & Face\"'\n---\nflowchart LR\n a[broken]"
    )
    later.write_text("flowchart LR\n a[later]")

    def fail_subset(self, font):
        raise StructError("cannot unpack this font table")

    monkeypatch.setattr(subset.Subsetter, "subset", fail_subset)
    args = ["render", str(broken), str(later), "--renderer", "mermaid", "--json"]
    assert in_own_thread(main, [*args, "--font", str(font), "--font", str(unused)]) == 1
    failed, succeeded = json.loads(capsys.readouterr().out)["results"]
    assert failed["source"] == str(broken)
    assert not failed["outputs"]
    problem, warning = failed["diagnostics"]
    assert (problem["severity"], problem["code"]) == ("error", "mermaid/font-subset")
    assert str(font) in problem["message"] and "cannot unpack this font table" in problem["message"]
    assert warning["code"] == "mermaid/font-unused"
    assert str(unused) in warning["message"]
    assert succeeded["ok"]
    assert ">later<" in later.with_suffix(".svg").read_text()
