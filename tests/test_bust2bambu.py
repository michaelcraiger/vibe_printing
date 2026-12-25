import argparse
import json
import re
import sys
import zipfile
from pathlib import Path

import pytest
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bust2bambu as b

CONFIG = {
    "printer": "A1", "plate": "Textured PEI Plate", "ams_slot": 2, "ip": "x", "serial": "S",
    "access_code": "c", "hunyuan_url": "http://x",
}  # fmt: skip


@pytest.fixture(autouse=True)
def opened(monkeypatch):
    pages = []
    monkeypatch.setattr(b.webbrowser, "open", lambda url: pages.append(url) or True)
    return pages


def sliced_file(path, **changes):
    settings = {
        "printer_model": "Bambu Lab A1", "curr_bed_type": "Textured PEI Plate",
        "nozzle_diameter": "0.4", "filament_type": "PLA", **changes,
    }  # fmt: skip
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Metadata/plate_1.gcode", "\n".join(f"; {k} = {v}" for k, v in settings.items()))
    return path


def test_glb_is_stood_up_scaled_cleaned_and_given_a_flat_base(tmp_path):
    bust = trimesh.creation.icosphere(subdivisions=3)
    bust.apply_scale([0.5, 2, 0.7])  # GLB: tallest along Y
    speck = trimesh.creation.icosphere(subdivisions=0, radius=0.01)
    speck.apply_translation([5, 5, 5])
    trimesh.util.concatenate([bust, speck]).export(tmp_path / "in.glb")

    assert b.prepare_model(tmp_path / "in.glb", tmp_path / "out.stl", 120, 256)

    out = trimesh.load(tmp_path / "out.stl")
    assert out.is_watertight
    assert out.bounds[:, 2] == pytest.approx([0, 120], abs=0.01)
    on_plate = abs(out.triangles[:, :, 2]).max(axis=1) < 1e-3
    assert out.area_faces[on_plate].sum() > 100


def test_too_tall_for_the_printer_is_refused(tmp_path):
    with pytest.raises(b.YeetError, match="Height"):
        b.prepare_model(tmp_path / "x.stl", tmp_path / "y.stl", 178, b.PRINTERS["A1 mini"])


@pytest.mark.parametrize(
    "changes",
    [
        {"printer_model": "Bambu Lab P1S"}, {"curr_bed_type": "Cool Plate"},
        {"nozzle_diameter": "0.6"}, {"filament_type": "PLA;PETG"},
    ],
)  # fmt: skip
def test_file_sliced_for_another_setup_is_refused(tmp_path, changes):
    b.check_sliced(sliced_file(tmp_path / "ok.gcode.3mf"), CONFIG)
    with pytest.raises(b.YeetError):
        b.check_sliced(sliced_file(tmp_path / "bad.gcode.3mf", **changes), CONFIG)


def test_preview_holds_the_model_and_escapes_the_title(tmp_path, opened):
    trimesh.creation.box([10, 20, 30]).export(tmp_path / "m.stl")
    b.show_preview(tmp_path / "m.stl", tmp_path / "p.html", "<b>me", "A1 mini")
    page = (tmp_path / "p.html").read_text()
    data = json.loads(re.search(r'<script id="mesh".*?>(.*?)</script>', page)[1])
    assert data["size"] == pytest.approx([10, 20, 30]) and data["plate"] == 180
    assert "&lt;b&gt;me" in page and "<b>me" not in page
    assert opened == [(tmp_path / "p.html").as_uri()]


@pytest.mark.parametrize(
    "answer, upload_only, expected",
    [("", False, []), ("n", False, []), ("y", False, ["upload", "start"]),
     ("", True, []), ("y", True, ["upload"])],
)  # fmt: skip
def test_nothing_is_sent_before_the_preview_and_a_yes(
    tmp_path, monkeypatch, opened, answer, upload_only, expected
):
    sent = []

    class FakePrinter:
        def __init__(self, config): pass
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def check_ready(self): pass
        def start(self, *_): sent.append("start")

    def reply(_):
        assert opened and not sent
        return answer

    trimesh.creation.box([10, 10, 30]).export(tmp_path / "me.stl")
    monkeypatch.setattr(b, "load_config", lambda: CONFIG)
    monkeypatch.setattr(b, "slice_model", lambda model, out, *a, **k: sliced_file(out))
    monkeypatch.setattr(b, "Printer", FakePrinter)
    monkeypatch.setattr(b, "upload", lambda *_: sent.append("upload"))
    monkeypatch.setattr("builtins.input", reply)
    b.run(argparse.Namespace(
        file=tmp_path / "me.stl", height=60, up=None, layer="0.16", no_supports=False,
        dry_run=False, upload_only=upload_only,
    ))  # fmt: skip
    assert sent == expected


def started(reports, old_error=0):
    printer = b.Printer(CONFIG)
    printer.state, sent = {"print_error": old_error}, []
    printer.send, printer.reports = sent.append, lambda _: iter(reports)
    printer.start("me.gcode.3mf", "Metadata/plate_1.gcode", "MD5")
    return sent[0]["print"]


def test_start_ignores_an_old_error_and_uses_the_right_ams_slot():
    command = started([{"print_error": 7}, {"gcode_state": "PREPARE"}], old_error=7)
    assert command["url"] == "ftp:///me.gcode.3mf"
    assert command["use_ams"] and command["ams_mapping"] == [1, -1, -1, -1, -1]


@pytest.mark.parametrize(
    "reports", [[{"print_error": 7}], [{"command": "project_file", "result": "fail"}], []]
)
def test_start_reports_failure(reports):
    with pytest.raises(b.YeetError):
        started(reports)
