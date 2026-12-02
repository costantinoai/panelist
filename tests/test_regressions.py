"""Failures found through authoring workflows, beyond the engine's initial happy paths."""

import json
import subprocess
import sys

import matplotlib.pyplot as plt
import pytest

from panelist.apply import apply_document
from panelist.document import LayoutDocumentError, validate
from panelist.edits import apply_edit
from test_engine import make_doc, make_fig


@pytest.mark.parametrize(
    "section,key,path",
    [
        ("page", "width_mm", "$.page"),
        ("source", "adapter", "$.source"),
        ("target", "type", "$.targets.left"),
        ("place", "rect_mm", "$.place[0]"),
        ("group", "members", "$.groups.b"),
        ("text", "text", "$.texts[0]"),
        ("anchor", "point", "$.texts[0].anchor"),
    ],
)
def test_missing_fields_report_the_json_path(section, key, path):
    doc = make_doc()
    doc["source"] = {"adapter": "figure.py"}
    objects = {
        "page": doc["page"],
        "source": doc["source"],
        "target": doc["targets"]["left"],
        "place": doc["place"][0],
        "group": doc["groups"]["b"],
        "text": doc["texts"][0],
        "anchor": doc["texts"][0]["anchor"],
    }
    del objects[section][key]
    with pytest.raises(LayoutDocumentError) as caught:
        validate(doc)
    assert f"{path}: missing key '{key}'" in str(caught.value)


@pytest.mark.parametrize("section", ["place", "groups", "styles", "overrides", "anchor"])
def test_nonstring_references_report_document_errors(section):
    doc = make_doc()
    if section == "place":
        doc["place"][0]["target"] = []
    elif section == "groups":
        doc["groups"]["b"]["members"] = [[]]
    elif section == "styles":
        doc["styles"]["apply_to"] = [[]]
    elif section == "overrides":
        doc["overrides"] = [{"target": [], "role": "title"}]
    else:
        doc["texts"][0]["anchor"]["target"] = []
    with pytest.raises(LayoutDocumentError, match="unknown target"):
        validate(doc)


def test_undo_first_placement_restores_original_frame():
    fig, targets = make_fig()
    doc = make_doc()
    doc["place"] = []
    apply_document(doc, fig, targets)
    before = tuple(targets["left"].get_position(original=True).bounds)
    new = apply_edit(doc, {"op": "place_axes", "target": "left", "rect_mm": [1, 2, 30, 40]})
    apply_document(new, fig, targets)
    apply_document(doc, fig, targets)
    assert targets["left"].get_position(original=True).bounds == pytest.approx(before)
    plt.close(fig)


def test_removing_owned_texts_keeps_source_texts():
    fig, targets = make_fig()
    doc = make_doc()
    apply_document(doc, fig, targets)
    doc["texts"] = []
    apply_document(doc, fig, targets)
    assert targets["note"] in fig.texts
    assert not [
        a for a in [*fig.texts, *fig.artists] if (a.get_gid() or "").startswith("panelist:")
    ]
    plt.close(fig)


def test_unsupported_text_move_is_rejected_before_mutation():
    fig, targets = make_fig()
    targets["note"] = targets["left"].text(0.1, 0.1, "Axes text")
    size = tuple(fig.get_size_inches())
    pos = tuple(targets["left"].get_position(original=True).bounds)
    with pytest.raises(ValueError, match="figure coordinates"):
        apply_document(make_doc(), fig, targets)
    assert tuple(fig.get_size_inches()) == size
    assert targets["left"].get_position(original=True).bounds == pos
    plt.close(fig)


def test_server_recovers_from_malformed_request():
    result = subprocess.run(
        [sys.executable, "-m", "panelist.cli", "serve"],
        input='[]\n{"id":2,"method":"shutdown"}\n',
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    error, bye = [json.loads(line) for line in result.stdout.splitlines()]
    assert error["id"] is None and "error" in error
    assert bye == {"id": 2, "result": "bye"}
