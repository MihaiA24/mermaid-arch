# mermaid-arch

Render Mermaid and D2 diagrams to SVG, PNG, single-page PDF, or standalone HTML. Use the CLI or
install the agent skill. Keep the editable sources beside your docs.

## Install

You need Python 3.12+ and [uv](https://docs.astral.sh/uv/). Get the wheel or source distribution
from [GitHub releases](https://github.com/MihaiA24/mermaid-arch/releases), not PyPI.

Run without installing:

```sh
uvx --from https://github.com/MihaiA24/mermaid-arch/releases/download/v0.2.0/mermaid_arch-0.2.0-py3-none-any.whl mermaid-arch doctor
```

Or install the CLI:

```sh
uv tool install https://github.com/MihaiA24/mermaid-arch/releases/download/v0.2.0/mermaid_arch-0.2.0-py3-none-any.whl
mermaid-arch doctor
```

As a dev dependency of another project, run as `uv run mermaid-arch`:

```sh
uv add --dev "mermaid-arch @ https://github.com/MihaiA24/mermaid-arch/releases/download/v0.2.0/mermaid_arch-0.2.0-py3-none-any.whl"
```

`doctor` reports the D2 executable, browser, fonts, and cached icons. If no system browser or
cached Playwright Chromium works, run `mermaid-arch install-browser`.

## Use

Try the examples from a checkout:

```sh
mermaid-arch render skills/mermaid-arch/examples/request-sequence.mmd -f svg -f png -f html --out-dir build/diagrams
mermaid-arch check skills/mermaid-arch/examples/data-pipeline.d2 --json
```

- Pass one or more `.mmd`, `.mermaid`, `.d2`, `.md`, or `.markdown` files. Fenced `mermaid` and `d2`
  blocks render as `<stem>-<n>.<format>` in file order. Diagnostics use the line numbers of the
  Markdown file.
- `render` writes SVG beside each source by default. Repeat `-f` for more formats, name one file
  with `-o`, or set the destination directory with `--out-dir`. The CLI rejects conflicting
  output paths.
- For stdin, use `-` and `--engine mermaid` or `--engine d2`. With `render`, also pass `-o FILE`.
- `--watch` rebuilds when a listed source changes. It does not watch D2 imports or the `--config`
  file.
- PNG uses the diagram's dimensions at 2× by default. Lower `--scale` if a side would exceed
  16,384 pixels. PDF uses one page at the diagram's size. PNG and PDF use light media.

### Renderers and configuration

**Mermaid sources.** The CLI bundles [Pele](https://pele.run) and Mermaid. Pele is the default.
Use `--renderer mermaid` for ELK, Mermaid themes, `look: handDrawn`, `themeCSS`, or diagram types
that Pele cannot draw. A source's `%% renderer: mermaid` or `%% renderer: pele` directive
overrides the flag.

Both renderers support `--preset archify`, Iconify icons, and `--font FILE`. Pass a shared JSON
config with `--config FILE`. Source frontmatter takes precedence over that file, and the file
overrides the preset. Pele replaces whole config blocks, not individual keys, and reads font
settings only from `--config`. See
[Mermaid authoring](skills/mermaid-arch/references/mermaid-authoring.md) for role classes,
legends, font embedding, and renderer differences.

**D2 sources.** CLI flags override `vars.d2-config`. Use `--target` to select a board and
`--sketch` for a hand-drawn diagram. The wrapper bundles D2 0.6.8. A `d2` on `PATH` takes
precedence unless you set `MERMAID_ARCH_D2`. See
[D2 authoring](skills/mermaid-arch/references/d2-authoring.md) for layout, board selection,
and dark exports.

Run `mermaid-arch render --help` for all options and source directives.

### Checked delivery

`check` compiles and validates diagrams without writing diagram outputs. Compiling does not detect
overlaps or verify that the diagram matches the code. Inspect the PNG before sharing it.

`render` finishes every conversion for a source before replacing its outputs. A compile,
validation, or conversion failure preserves the previous files for that source. Other sources
in the batch still run. Each replacement is atomic, but an I/O failure can leave a partly
updated set.

Use `render --verify` in CI to compare existing files with a new render without writing diagram
outputs. Match the fonts, Chromium, and icon packs used for the original render. `--json` reports
diagnostics, the renderer, output sizes and SHA-256 values, and the fonts and icon packs used.
Exit codes are `0` for success, including warnings, `1` for render or check failures, and `2`
for invalid usage.

### HTML viewer

The HTML file embeds the diagram and editable source. It works offline and supports pan, zoom,
downloads, and printing. A pinned theme keeps its own colors when the viewer changes themes.
The Archify preset follows the reader's system color scheme. Use the CLI if browser limits
prevent PNG export from the viewer.

### Known limitations

- Both Mermaid renderers keep explicit `classDef` and `style` colors in dark mode. Check
  contrast in both themes.
- Under Mermaid, some shapes and chart elements keep their theme colors with `--preset archify`.
  Hand-drawn mindmaps and block diagrams keep Mermaid's node colors.
- Pele fits wide logos into square icon boxes. Without `--preset archify`, legend swatches in
  HTML keep their light colors. Edges over explicitly colored nodes or subgraphs have an
  outline in the canvas color.
- For reproducible Gantt charts, date the first task and set `todayMarker off`.

## Offline rendering

Rendering runs locally, and Chromium blocks external requests. D2 can still fetch remote assets.
Use trusted diagrams and local assets.

The CLI downloads an Iconify pack from unpkg only when a diagram needs it. The CLI does not
refresh cached packs. Pin a pack with `--icon-pack mdi=mdi@1.2.3` to use the same release on each
machine. For offline rendering, put each pack's `icons.json` in the cache's `icons/` directory
as `<prefix>.json` or `<prefix>@<version>.json`. The default directory is
`~/.cache/mermaid-arch/icons`. `doctor` shows the date from each pack's `lastModified` field.

## Install the skill

The [skill](skills/mermaid-arch/SKILL.md) runs its pinned CLI release through `uvx`.

For Claude Code:

```sh
claude plugin marketplace add MihaiA24/mermaid-arch   # append #v0.2.0 to stay on a release
claude plugin install mermaid-arch@mermaid-arch
```

Untagged installs follow `main`. If you do not have a GitHub SSH key, set
`CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1`.

For agents supported by the [skills installer](https://github.com/vercel-labs/skills):

```sh
npx skills add MihaiA24/mermaid-arch --skill mermaid-arch
```

## Environment

| Variable | Meaning |
| --- | --- |
| `MERMAID_ARCH_CHROMIUM` | Chromium or Chrome executable. An invalid override fails without fallback. |
| `MERMAID_ARCH_D2` | D2 executable. Overrides `PATH` and the bundled binary. |
| `MERMAID_ARCH_CACHE` | Cache root. Icon packs go in `icons/`. |
| `XDG_CACHE_HOME` | Cache base when `MERMAID_ARCH_CACHE` is unset. Defaults to `~/.cache`. |

## Develop

```sh
uv sync --frozen
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
```

Set `MERMAID_ARCH_REQUIRE_BROWSER=1` to fail rather than skip browser tests when no browser
launches. Test icon packs work offline.

When updating Mermaid or Pele, update the bundle, its version constant, and the checksum and
license in [third-party notices](THIRD_PARTY_NOTICES.md). Check the examples in both color
schemes, with and without `--preset archify`. For Mermaid, also check `BUNDLED_LAYOUTS` and
`BUNDLED_THEMES`.

For a release, update `pyproject.toml` and the pins in `README.md` and `skills/mermaid-arch/SKILL.md`.
Commit, tag, and push `vX.Y.Z`. The wheel links work after the release job publishes the artifacts.

MIT. See [LICENSE](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md).
