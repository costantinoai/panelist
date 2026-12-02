"""Export: a fresh run of the plotting code with the layout applied, saved beside the script with
fonts embedded; never over an existing file unless asked, never under another suffix."""

import json
import shutil
from pathlib import Path

import pytest

from panelist.cli import main
from panelist.export import export, export_path

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def demo(tmp_path):
    (tmp_path / "panelist-layouts").mkdir()
    shutil.copy(ROOT / "examples/demo/demo_figure.py", tmp_path / "demo_figure.py")
    layout = tmp_path / "panelist-layouts" / "demo.layout.json"
    shutil.copy(ROOT / "examples/demo/panelist-layouts/demo.layout.json", layout)
    return layout


def test_export_path_is_beside_the_script(demo):
    assert export_path(demo, "pdf") == demo.parent.parent / "demo.pdf"
    assert (
        export_path(demo.parent / "demo.compact.layout.json", "png")
        == demo.parent.parent / "demo_compact.png"
    )


def test_pdf_embeds_truetype_fonts_and_never_overwrites(demo):
    doc = json.loads(demo.read_text())
    r = export(demo, doc, "pdf")
    out = Path(r["path"])
    assert out == demo.parent.parent / "demo.pdf" and r["bytes"] > 1000
    data = out.read_bytes()
    assert (
        b"/FontFile2" in data and b"/Type3" not in data
    )  # TrueType embedded (fonttype 42), no Type 3
    before = out.stat().st_mtime_ns
    assert export(demo, doc, "pdf") == {"path": str(out), "exists": True}
    assert out.stat().st_mtime_ns == before
    assert export(demo, doc, "pdf", overwrite=True)["bytes"] > 1000


def test_png_tiff_and_svg_at_the_page_size(demo):
    from PIL import Image

    doc = json.loads(demo.read_text())
    w_mm, h_mm = doc["page"]["width_mm"], doc["page"]["height_mm"]
    for fmt in ("png", "tiff"):
        with Image.open(export(demo, doc, fmt, dpi=200)["path"]) as im:
            assert (
                abs(im.size[0] - w_mm / 25.4 * 200) <= 1
                and abs(im.size[1] - h_mm / 25.4 * 200) <= 1
            )
    svg = Path(export(demo, doc, "svg")["path"]).read_text()
    assert "<text" in svg  # text stays text (svg.fonttype none)


@pytest.mark.parametrize("kw, msg", [({"fmt": "jpg"}, "format"), ({"dpi": 10}, "dpi")])
def test_bad_requests_are_refused(demo, kw, msg):
    with pytest.raises(ValueError, match=msg):
        export(demo, json.loads(demo.read_text()), **kw)


def test_never_writes_under_another_suffix(demo):
    with pytest.raises(ValueError, match="does not end in"):
        export(demo, json.loads(demo.read_text()), "pdf", out=demo.parent.parent / "demo_figure.py")
    assert (demo.parent.parent / "demo_figure.py").read_text().startswith(('"""', "import", "#"))


def test_cli_apply_embeds_fonts_and_takes_dpi(demo, tmp_path):
    out = tmp_path / "x.pdf"
    assert (
        main(
            [
                "apply",
                str(demo),
                str(demo.parent.parent / "demo_figure.py"),
                "-o",
                str(out),
                "--dpi",
                "150",
            ]
        )
        == 0
    )
    assert b"/FontFile2" in out.read_bytes()


def test_the_canvas_offers_what_export_accepts():
    """Export's formats and dpi range are written in Python and TypeScript: the same values."""
    import re
    from pathlib import Path

    from panelist.export import DPI_RANGE, FORMATS

    ts = (Path(__file__).resolve().parents[1] / "editor/canvas/protocol.ts").read_text()
    assert (
        tuple(re.findall(r'\["(\w+)", "\w+"\]', ts.split("EXPORT_FORMATS")[1].split(";")[0]))
        == FORMATS
    )
    assert (
        tuple(
            int(v)
            for v in re.search(r"EXPORT_DPI: \[number, number\] = \[(\d+), (\d+)\]", ts).groups()
        )
        == DPI_RANGE
    )
