import argparse
import json
import os
import re
import subprocess
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import numpy as np
import pytest
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import vibe_printing as b

CONFIG = {
    "printer": "A1", "plate": "Textured PEI Plate", "ams_slot": 2, "ip": "x", "serial": "S",
    "access_code": "c", "hunyuan_url": "http://x",
}  # fmt: skip


@pytest.fixture(autouse=True)
def opened(monkeypatch):
    pages = []
    monkeypatch.setattr(b.webbrowser, "open", lambda url: pages.append(url) or True)
    return pages


def options(*what, **changes):
    return argparse.Namespace(**{
        "what": [str(w) for w in what], "ai": None, "bust": False, "height": None, "up": None,
        "layer": None, "no_supports": False, "cut": None, "turn": 0, "dry_run": False,
        "upload_only": False, "yes": False, **changes,
    })  # fmt: skip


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

    assert b.prepare_model(
        tmp_path / "in.glb", tmp_path / "out.stl", "A1", 120, cut=3, tidy=True
    )

    out = trimesh.load(tmp_path / "out.stl")
    assert out.is_watertight
    assert out.bounds[:, 2] == pytest.approx([0, 120], abs=0.01)
    on_plate = abs(out.triangles[:, :, 2]).max(axis=1) < 1e-3
    assert out.area_faces[on_plate].sum() > 100


def scanned_person(path):
    """Like a real scan: Y-up, rough, open underneath, with a hole in the hair. Nose faces +Z."""
    body = trimesh.creation.icosphere(subdivisions=5)
    body.apply_scale([0.12, 0.3, 0.1])
    body.vertices[body.vertices[:, 2] > 0.095] *= 1.15  # nose
    body.vertices += np.random.default_rng(0).normal(scale=0.0004, size=body.vertices.shape)
    middle = body.triangles_center
    keep = (middle[:, 1] > -0.2) & (np.linalg.norm(middle - [0, 0.28, -0.03], axis=1) > 0.02)
    body.update_faces(keep)
    body.remove_unreferenced_vertices()
    assert not body.is_watertight
    body.export(path)
    return path


@pytest.mark.parametrize("turn, axis, side", [(0, 1, -1), (90, 0, 1), (180, 1, 1)])
def test_open_scan_is_closed_cut_and_turned(tmp_path, turn, axis, side):
    scan = scanned_person(tmp_path / "scan.obj")
    assert b.prepare_model(
        scan, tmp_path / "out.stl", "A1", 150, up="y", cut=15, turn=turn, tidy=True
    )
    out = trimesh.load(tmp_path / "out.stl")
    assert out.is_watertight and out.extents[2] == pytest.approx(150, abs=0.01)
    on_plate = abs(out.triangles[:, :, 2]).max(axis=1) < 1e-3
    assert out.area_faces[on_plate].sum() > 1000
    out.apply_translation(-out.center_mass)
    nose = out.vertices[np.argmax(np.abs(out.vertices[:, axis]))]
    assert np.sign(nose[axis]) == side


def test_too_tall_for_the_printer_is_refused(tmp_path):
    with pytest.raises(b.YeetError, match="Height"):
        b.prepare_model(tmp_path / "x.stl", tmp_path / "y.stl", "A1 mini", 178)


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
    [(EOFError, False, []), ("", False, []), ("n", False, []), ("y", False, ["upload", "start"]),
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
        if answer is EOFError:
            raise EOFError
        return answer

    trimesh.creation.box([10, 10, 30]).export(tmp_path / "me.stl")
    monkeypatch.setattr(b, "load_config", lambda: CONFIG)
    monkeypatch.setattr(b, "slice_model", lambda model, out, *a, **k: sliced_file(out))
    monkeypatch.setattr(b, "Printer", FakePrinter)
    monkeypatch.setattr(b, "upload", lambda *_: sent.append("upload"))
    monkeypatch.setattr("builtins.input", reply)
    b.run(options(tmp_path / "me.stl", upload_only=upload_only))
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


def printer_reporting(*reports):
    """A printer that has these reports waiting and sends each reply in `answers` when asked for its status."""
    printer = b.Printer(CONFIG)
    printer.answers, printer.sent = [], []

    def send(message):
        printer.sent.append(message)
        if printer.answers:
            report(printer.answers.pop(0))

    def report(status):
        printer.messages.put(json.dumps({"print": status}))

    for status in reports:
        report(status)
    printer.send = send
    return printer


def test_only_an_idle_printer_with_the_right_nozzle_is_ready():
    printer = printer_reporting()
    printer.answers = [{"gcode_state": "IDLE", "nozzle_diameter": "0.4"}]
    printer.check_ready()
    for status, problem in (({"gcode_state": "RUNNING"}, "busy"), ({"gcode_state": "IDLE", "nozzle_diameter": "0.6"}, "0.6 mm")):
        printer.answers = [status]
        with pytest.raises(b.YeetError, match=problem):
            printer.check_ready()


def test_what_happened_during_the_question_is_not_mistaken_for_the_start():
    printer = printer_reporting({"gcode_state": "IDLE"}, {"print_error": 7}, {"gcode_state": "RUNNING"})
    printer.answers = [{"gcode_state": "RUNNING"}]
    with pytest.raises(b.YeetError, match="busy"):
        printer.check_ready()
    assert printer.messages.empty()


def test_the_printer_is_checked_again_after_the_yes(tmp_path, monkeypatch):
    calls = []

    class FakePrinter:
        def __init__(self, config): pass
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def check_ready(self):
            calls.append("check")
            if len(calls) > 2:
                raise b.YeetError("The printer is busy (RUNNING). Nothing was started.")
        def start(self, *_): calls.append("start")

    trimesh.creation.box([10, 10, 30]).export(tmp_path / "me.stl")
    monkeypatch.setattr(b, "load_config", lambda: CONFIG)
    monkeypatch.setattr(b, "slice_model", lambda model, out, *a, **k: sliced_file(out))
    monkeypatch.setattr(b, "Printer", FakePrinter)
    monkeypatch.setattr(b, "upload", lambda *_: calls.append("upload"))
    monkeypatch.setattr("builtins.input", lambda _: "y")
    with pytest.raises(b.YeetError, match="busy"):
        b.run(options(tmp_path / "me.stl"))
    assert calls == ["check", "upload", "check"]


@pytest.mark.parametrize("line", [
    "; model printing time: 9m 1s; total estimated time: 15m 2s", "; estimated printing time (normal mode) = 15m 2s",
])  # fmt: skip
def test_the_print_time_is_shown(tmp_path, capsys, line):
    b.check_sliced(sliced_file(tmp_path / "ok.gcode.3mf", filament_type=f"PLA\n{line}"), CONFIG)
    assert "print time: 15m 2s\n" in capsys.readouterr().out


# ---------------------------------------------------------------- Flashforge


@pytest.fixture
def flashforge(monkeypatch):
    """A printer on this computer that answers like an AD5X, and keeps what it was sent."""
    spool = {"slotId": 2, "hasFilament": True, "materialName": "PLA", "materialColor": "#00FF00"}
    printer = argparse.Namespace(
        detail={"status": "ready", "pid": "0026", "nozzleModel": "0.4mm",
                "matlStationInfo": {"slotInfos": [spool]}},
        after_start="heating", refuse={}, silent=set(), asked=[], sent={}, spool=spool,
    )  # fmt: skip

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            path, body = self.path[1:], self.rfile.read(int(self.headers["Content-Length"]))
            printer.asked.append(path)
            if path == "uploadGcode":
                printer.sent[path] = dict(self.headers.items()), body  # Keeps the capitals.
                who = dict(self.headers.items())
            else:
                who = printer.sent[path] = json.loads(body)
            answer = {"code": 0, "message": "Success"}
            if who.get("serialNumber") != "SN1":
                answer = {"code": 1, "message": "SN is different"}
            elif who.get("checkCode") != "c":
                answer = {"code": 1, "message": "Access code is different"}
            elif path in printer.refuse:
                answer = {"code": printer.refuse[path], "message": "Sorry"}
            elif path == "printGcode":
                printer.detail["status"] = printer.after_start
            elif path == "detail":
                answer["detail"] = printer.detail
            if path in printer.silent:
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(answer).encode())

        def log_message(self, *_): pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, args=[0.01], daemon=True).start()
    clock = iter(range(0, 10**6, 10))  # So that waiting for a start takes no time.
    monkeypatch.setattr(b.time, "sleep", lambda _: None)
    monkeypatch.setattr(b.time, "monotonic", lambda: next(clock))
    printer.config = {
        **CONFIG, "printer": "AD5X", "ip": "127.0.0.1", "serial": "SN1", "http_port": server.server_port,
    }  # fmt: skip
    yield printer
    server.shutdown()
    server.server_close()


def test_a_flashforge_prints_after_a_yes(flashforge, tmp_path, monkeypatch):
    flashforge.detail["status"] = "completed"  # The last print finished.
    path = sliced_file(tmp_path / 'my "hook".gcode.3mf', printer_model="Flashforge AD5X")
    monkeypatch.setattr(b, "load_config", lambda: flashforge.config)
    monkeypatch.setattr("builtins.input", lambda _: "n")
    b.run(options(path))
    assert flashforge.asked == ["detail"]

    monkeypatch.setattr("builtins.input", lambda _: "y")
    b.run(options(path))
    assert flashforge.asked[1:] == ["detail", "uploadGcode", "detail", "printGcode", "detail"]
    headers, body = flashforge.sent["uploadGcode"]
    assert headers["printNow"] == "false" and headers["fileSize"] == str(path.stat().st_size)
    assert path.read_bytes() in body and b'name="gcodeFile"; filename="my_hook_.gcode.3mf"' in body
    job = flashforge.sent["printGcode"]
    assert job["fileName"] == "my_hook_.gcode.3mf" and job["levelingBeforePrint"] is True
    assert job["useMatlStation"] is True and job["gcodeToolCnt"] == 1
    assert job["materialMappings"] == [{
        "toolId": 0, "slotId": 2, "materialName": "PLA",
        "toolMaterialColor": "#00FF00", "slotMaterialColor": "#00FF00",
    }]  # fmt: skip


def test_flashforge_without_slots(flashforge):
    flashforge.config["ams_slot"] = 0
    printer = b.FlashforgePrinter(flashforge.config)
    printer.check_ready()
    printer.start("me.gcode.3mf", None, None)
    assert flashforge.sent["printGcode"]["useMatlStation"] is False
    assert flashforge.sent["printGcode"]["materialMappings"] == []
    flashforge.config["printer"] = "Adventurer 5M"
    flashforge.detail |= {"pid": 35, "status": "ready"}
    printer.check_ready()
    printer.start("me.gcode.3mf", None, None)
    assert set(flashforge.sent["printGcode"]) == {
        "serialNumber", "checkCode", "fileName", "levelingBeforePrint",
    }  # fmt: skip


@pytest.mark.parametrize("detail, spool, config, problem", [
    ({"status": "printing"}, {}, {}, "busy"),
    ({"status": "error", "errorCode": "E0088"}, {}, {}, "E0088"),
    ({"pid": 36}, {}, {}, "is Adventurer 5M Pro"),
    ({"pid": 99}, {}, {}, "a different model"),
    ({"nozzleModel": "0.6mm"}, {}, {}, "0.6 mm"),
    ({}, {"hasFilament": False}, {}, "slot 2 is empty"),
    ({"matlStationInfo": None}, {}, {}, "slot 2 is empty"),
    ({}, {"materialName": "PETG"}, {}, "holds PETG"),
    ({}, {}, {"serial": "SN2"}, "serial number"),
    ({}, {}, {"access_code": "x"}, "access code"),
])  # fmt: skip
def test_a_flashforge_that_isnt_ready_is_explained(flashforge, detail, spool, config, problem):
    flashforge.spool.update(spool)
    flashforge.detail.update(detail)
    with pytest.raises(b.YeetError, match=problem):
        b.FlashforgePrinter({**flashforge.config, **config}).check_ready()


def test_flashforge_lan_mode_off_and_unreachable(flashforge):
    flashforge.refuse["detail"] = -2
    with pytest.raises(b.YeetError, match="Turn on LAN Only mode"):
        b.FlashforgePrinter(flashforge.config).check_ready()
    with pytest.raises(b.YeetError, match="Can't reach the printer"):
        b.FlashforgePrinter({**flashforge.config, "http_port": 1}).check_ready()


def test_flashforge_start_is_asked_for_once_and_checked(flashforge):
    printer = b.FlashforgePrinter(flashforge.config)
    flashforge.silent.add("printGcode")  # It starts, but its reply gets lost.
    printer.start("me.gcode.3mf", None, None)
    assert flashforge.asked.count("printGcode") == 1
    for after_start, problem in (("ready", "didn't confirm"), ("error", "reported error")):
        flashforge.after_start = after_start
        with pytest.raises(b.YeetError, match=problem):
            printer.start("me.gcode.3mf", None, None)
    flashforge.silent.clear()
    flashforge.refuse["printGcode"] = 2
    with pytest.raises(b.YeetError, match="close that first"):
        printer.start("me.gcode.3mf", None, None)


@pytest.mark.parametrize("printer, layer, process, filament, extra", [
    ("A1", "0.20", "0.20mm Standard @BBL A1", "Bambu PLA Basic @BBL A1", False),
    ("Adventurer 5M", "0.20", "0.20mm Standard @Flashforge AD5M 0.4 Nozzle", "Flashforge PLA Basic", False),
    ("Adventurer 5M", "0.16", "0.20mm Standard @Flashforge AD5M 0.4 Nozzle", "Flashforge PLA Basic", True),
])  # fmt: skip
def test_each_printer_is_sliced_with_its_own_presets(
    tmp_path, monkeypatch, printer, layer, process, filament, extra
):
    machines = {"A1": "Bambu Lab A1 0.4 nozzle", "Adventurer 5M": "Flashforge Adventurer 5M 0.4 Nozzle"}
    folder = tmp_path / ("BBL" if printer == "A1" else "Flashforge")
    for kind, name in (("machine", machines[printer]), ("process", process), ("filament", filament)):
        (folder / kind).mkdir(parents=True)
        (folder / kind / f"{name}.json").write_text(json.dumps({"compatible_printers": [machines[printer]]}))
    commands = []

    def run(command, **_):
        commands.append(command)
        (tmp_path / "o.gcode.3mf").touch()
        return argparse.Namespace(returncode=0, stdout="", stderr="")

    monkeypatch.setenv("ORCA_PROFILES", str(tmp_path / "BBL"))
    monkeypatch.setattr(b, "find_slicer", lambda: Path("orca"))
    monkeypatch.setattr(b.subprocess, "run", run)
    b.slice_model(tmp_path / "m.stl", tmp_path / "o.gcode.3mf", {**CONFIG, "printer": printer}, layer, True, False)
    command = commands[0]
    assert command[2] == f"{folder / 'machine' / machines[printer]}.json;{folder / 'process' / process}.json"
    assert command[4] == f"{folder / 'filament' / filament}.json"
    assert (command[command.index("--layer-height") + 1] == layer) if extra else "--layer-height" not in command


def test_a_sliced_file_without_a_model_still_works(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(b, "load_config", lambda: CONFIG)
    b.run(options(sliced_file(tmp_path / "me.gcode.3mf"), dry_run=True))
    assert "no preview" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["m.stl", "m.glb", "m.ply"])
def test_a_damaged_model_is_explained(tmp_path, name):
    (tmp_path / name).write_bytes(b"\x80\x99 not a model")
    with pytest.raises(b.YeetError, match=f"can't read {name}"):
        b.prepare_model(tmp_path / name, tmp_path / "out.stl", "A1")


def fake_mac(monkeypatch, scan_result=0, tools=0, build=0):
    """Pretend to be macOS: the 'scanner' writes an OBJ like Object Capture does."""
    calls = []

    def run(command, **_):
        calls.append([str(c) for c in command])
        code = {"xcode-select": tools, "xcrun": build}.get(calls[-1][0], scan_result)
        if calls[-1][0] not in ("xcode-select", "xcrun") and code == 0:
            scanned_person(Path(calls[-1][2]) / "baked_mesh.obj")
        return argparse.Namespace(returncode=code, stdout="", stderr="oops")

    monkeypatch.setattr(b.sys, "platform", "darwin")
    monkeypatch.setattr(b.subprocess, "run", run)
    return calls


def photo_folder(tmp_path, count):
    (tmp_path / "me").mkdir()
    for i in range(count):
        (tmp_path / "me" / f"{i}.HEIC").touch()
    return tmp_path / "me"


def test_folder_of_photos_is_scanned(tmp_path, monkeypatch):
    calls = fake_mac(monkeypatch)
    photos = photo_folder(tmp_path, 40)
    assert b.scan_to_model(photos, tmp_path / "o").name == "baked_mesh.obj"
    assert calls[-1][1:] == [str(photos), str(tmp_path / "o")]


@pytest.mark.parametrize(
    "count, problem, message",
    [(5, {}, "Found 5"), (40, {"tools": 2}, "xcode-select --install"),
     (40, {"build": 1}, "oops"), (40, {"scan_result": 1}, "didn't work")],
)  # fmt: skip
def test_scan_problems_are_explained(tmp_path, monkeypatch, count, problem, message):
    fake_mac(monkeypatch, **problem)
    with pytest.raises(b.YeetError, match=message):
        b.scan_to_model(photo_folder(tmp_path, count), tmp_path / "o")


# ---------------------------------------------------------------- objects from a description


def box(path, size=(20, 20, 10), at=(0, 0, 5)):
    shape = trimesh.creation.box(size)
    shape.apply_translation(at)
    shape.export(path)


def reply(code, words="Here you are."):
    return f"{words}\n\n```scad\n{code}\n```\n"


@pytest.fixture
def studio(tmp_path, monkeypatch):
    """An AI that gives the replies it's told to, and an OpenSCAD that rejects 'bad' designs."""
    studio = argparse.Namespace(replies=[], questions=[], folder=tmp_path)

    def ask(_, question):
        studio.questions.append(question)
        return studio.replies.pop(0)

    def build(design, out):
        code = design.read_text()
        if "bad" in code:
            return ["ERROR: Parser error in line 3"]
        box(out, at=(0, 0, 5))
        if "floating" in code:
            parts = [trimesh.load(out, force="mesh"), trimesh.creation.icosphere(radius=3)]
            parts[1].apply_translation([0, 0, 40])
            trimesh.util.concatenate(parts).export(out)
        return []

    monkeypatch.setattr(b, "HERE", tmp_path)
    monkeypatch.setattr(b, "ask_ai", ask)
    monkeypatch.setattr(b, "compile_design", build)
    real = Path(b.__file__).parent
    for name in ("design_guide.md", "preview.html"):
        (tmp_path / name).write_text((real / name).read_text("utf-8"), "utf-8")
    return studio


def design(studio, change=None):
    b.make_design(
        "a hook", studio.folder / "hook.scad", studio.folder / "hook.stl", ["ai"], "A1", change
    )
    return (studio.folder / "hook.scad").read_text()


def test_mistakes_go_back_to_the_ai_until_the_design_works(studio):
    studio.replies = ["I'd rather chat.", reply("bad();"), reply("floating();"), reply("good();")]
    assert design(studio) == "good();\n"
    assert "no ```scad block" in studio.questions[1]
    assert "bad();" in studio.questions[2] and "Parser error in line 3" in studio.questions[2]
    assert "1 of its 2 pieces float" in studio.questions[3] and "bad();" not in studio.questions[3]
    assert all("a hook" in q and "246 x 246 x 251 mm" in q for q in studio.questions)
    assert not list(studio.folder.glob(".*"))  # No drafts left behind.


def test_a_design_that_never_works_changes_nothing(studio):
    (studio.folder / "hook.scad").write_text("old();\n")
    box(studio.folder / "hook.stl")
    before = (studio.folder / "hook.stl").read_bytes()
    studio.replies = [reply("bad();")] * b.DESIGN_TRIES
    with pytest.raises(b.YeetError, match="Parser error"):
        design(studio, change="bigger")
    assert (studio.folder / "hook.scad").read_text() == "old();\n"
    assert (studio.folder / "hook.stl").read_bytes() == before


def test_a_usable_design_is_kept_with_a_warning(studio, capsys):
    studio.replies = [reply("floating();")] + [reply("bad();")] * (b.DESIGN_TRIES - 1)
    assert design(studio) == "floating();\n"
    assert "Warning: 1 of its 2 pieces float" in capsys.readouterr().out


def test_a_usable_design_survives_the_ai_failing(studio, monkeypatch):
    replies = [reply("floating();")]

    def ask(*_):
        if not replies:
            raise b.YeetError("usage limit reached")
        return replies.pop()

    monkeypatch.setattr(b, "ask_ai", ask)
    assert design(studio) == "floating();\n"


def test_a_change_that_cannot_be_shown_is_undone(studio, monkeypatch, capsys):
    scad, stl = studio.folder / "hook.scad", studio.folder / "hook.stl"
    scad.write_text("old();\n")
    box(stl)
    before = stl.read_bytes()
    studio.replies = [reply("huge();")]
    monkeypatch.setattr(b, "find_ai", lambda _: ["ai"])
    answers = iter(["bigger", ""])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))

    def show():
        if "huge" in scad.read_text():
            raise b.YeetError("too big")
        return True

    assert b.refine("a hook", scad, stl, None, "A1", show)
    assert scad.read_text() == "old();\n" and stl.read_bytes() == before
    assert "hasn't changed" in capsys.readouterr().out


@pytest.mark.parametrize(
    "code, allowed",
    [('import("/etc/passwd");', False), ("include <x.scad>", False), ("use<x.scad>", False),
     ('import /* x */ ("x.stl");', False), ('surface("x.png");', False), ('text("import (me)"); // use <this>', True)],
)  # fmt: skip
def test_designs_cant_read_other_files(code, allowed):
    assert (b.check_code(code) == []) == allowed


def test_too_big_for_the_printer_is_a_problem(tmp_path):
    box(tmp_path / "m.stl", size=(200, 20, 10))
    assert b.check_shape(tmp_path / "m.stl", "A1") == []
    assert "only 170 x 170 x 175 mm fits" in b.check_shape(tmp_path / "m.stl", "A1 mini")[0]


def test_hollow_inside_is_not_a_floating_piece(tmp_path):
    outside, inside = trimesh.creation.box([20, 20, 20]), trimesh.creation.box([10, 10, 10])
    inside.invert()
    trimesh.util.concatenate([outside, inside]).export(tmp_path / "m.stl")
    assert b.check_shape(tmp_path / "m.stl", "A1") == []


def test_objects_keep_their_size_and_all_their_pieces(tmp_path):
    big, tiny = trimesh.creation.icosphere(4, 20), trimesh.creation.box([1, 1, 1])
    tiny.apply_translation([30, 0, -19.5])
    trimesh.util.concatenate([big, tiny]).export(tmp_path / "in.stl")
    b.prepare_model(tmp_path / "in.stl", tmp_path / "out.stl", "A1")
    out = trimesh.load(tmp_path / "out.stl", force="mesh")
    assert len(out.split()) == 2
    assert out.extents == pytest.approx([50.5, 40, 40], abs=0.1) and out.bounds[0][2] == 0


@pytest.mark.parametrize("size, message", [((1, 1, 2), "--height"), ((300, 9, 9), "too big")])
def test_wrong_scale_is_refused(tmp_path, size, message):
    box(tmp_path / "in.stl", size=size)
    with pytest.raises(b.YeetError, match=message):
        b.prepare_model(tmp_path / "in.stl", tmp_path / "out.stl", "A1")


def test_describe_refine_undo_and_slice(studio, monkeypatch, opened):
    monkeypatch.setattr(b, "load_config", lambda: CONFIG)
    monkeypatch.setattr(b, "find_ai", lambda _: ["ai"])
    monkeypatch.setattr(b, "find_openscad", lambda: "openscad")
    monkeypatch.setattr(b.sys.stdin, "isatty", lambda: True, raising=False)
    sliced = []
    monkeypatch.setattr(
        b, "slice_model",
        lambda model, out, config, layer, *_: sliced.append(layer) or sliced_file(out),
    )  # fmt: skip
    studio.replies = [reply("one();"), reply("two();")] + [reply("bad();")] * b.DESIGN_TRIES
    answers = iter(["undo", "rounder", "impossible", "undo", ""])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    b.run(options("a", "hook", "for", "my", "Dad's", "coat", dry_run=True))
    saved = studio.folder / "designs" / "hook_dad_s_coat.scad"
    assert saved.read_text() == "one();\n"  # "undo" went back past "two"; "impossible" did nothing.
    assert "one();" in studio.questions[1] and "rounder" in studio.questions[1]
    assert "two();" in studio.questions[2]
    assert len(opened) == 3 and sliced == ["0.20"]
    assert b.name_design("a hook for my dad's coat").name == "hook_dad_s_coat_2.scad"


def test_a_mistyped_file_name_is_not_designed(monkeypatch):
    monkeypatch.setattr(b, "load_config", lambda: CONFIG)
    for name in ("hook.stl", "designs/hook.scad", "~/face.jpg"):
        with pytest.raises(b.YeetError, match="No such file"):
            b.run(options(name))


def test_choosing_an_ai(monkeypatch):
    installed = {"codex", "ollama"}
    monkeypatch.setattr(b.shutil, "which", lambda n: f"/bin/{n}" if n in installed else None)
    assert b.find_ai()[:2] == ["/bin/codex", "exec"]
    assert b.find_ai("ollama run qwen3-coder") == ["/bin/ollama", "run", "qwen3-coder"]
    with pytest.raises(b.YeetError, match="isn't installed"):
        b.find_ai("claude")
    installed.clear()
    with pytest.raises(b.YeetError, match="need an AI"):
        b.find_ai()


def test_ai_command_gets_the_question_and_its_failure_is_shown():
    echo = [sys.executable, "-c", "import sys; print(sys.stdin.read().upper())"]
    assert b.ask_ai(echo, "grün").strip() == "GRÜN"
    with pytest.raises(b.YeetError, match="please log in"):
        b.ask_ai([sys.executable, "-c", "print('please log in'); raise SystemExit(1)"], "x")


def openscad_or_skip():
    try:
        return b.find_openscad()
    except b.YeetError:
        pytest.skip("OpenSCAD isn't installed")


@pytest.mark.parametrize(
    "code, problem",
    [("cube(10);", None), ("cube(10", "Parser error"), ("cube(10); foo();", "unknown module"),
     ("// nothing", "empty"), ("square(9);", "not a 3D object")],
)  # fmt: skip
def test_real_openscad_reports_problems(tmp_path, code, problem):
    openscad_or_skip()
    (tmp_path / "d.scad").write_text(code)
    problems = b.compile_design(tmp_path / "d.scad", tmp_path / "d.stl")
    assert problem in " ".join(problems) if problem else problems == []
    assert (tmp_path / "d.stl").exists() == (code.startswith("cube(10);"))


# ---------------------------------------------------------------- set up by an agent


@pytest.fixture
def mac(tmp_path, monkeypatch):
    """A Mac with no terminal, where someone types 'secret' in the window."""
    windows = []

    def run(command, **_):
        windows.append(command)
        return argparse.Namespace(returncode=0, stdout="secret\n", stderr="")

    monkeypatch.setattr(b, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(b.sys, "platform", "darwin")
    monkeypatch.setattr(b.sys.stdin, "isatty", lambda: False, raising=False)
    monkeypatch.setattr(b.subprocess, "run", run)
    return windows


def set_up(monkeypatch, *options):
    monkeypatch.setattr(sys, "argv", ["vibe", "--setup", *options])
    b.main()


def test_setup_from_options_asks_for_the_code_in_a_window(mac, monkeypatch, capsys):
    set_up(monkeypatch, "--printer", "P1S", "--plate", "Textured PEI Plate")
    assert not mac and b.load_config()["printer"] == "P1S"  # No printer details yet: no window.
    set_up(monkeypatch, "--ip", "10.0.0.5", "--serial", "ab1", "--slot", "2")
    config = b.load_config()
    assert len(mac) == 1 and mac[0][0] == "osascript"
    assert (config["printer"], config["serial"], config["ams_slot"]) == ("P1S", "AB1", 2)
    assert config["access_code"] == "secret" and "secret" not in capsys.readouterr().out
    assert b.CONFIG_PATH.stat().st_mode & 0o777 == 0o600
    set_up(monkeypatch, "--slot", "0")
    assert len(mac) == 1 and b.load_config()["access_code"] == "secret"
    set_up(monkeypatch, "--new-code")
    assert len(mac) == 2


def test_setup_of_a_printer_without_slots(mac, monkeypatch):
    set_up(monkeypatch, "--printer", "P1S", "--plate", "Textured PEI Plate", "--slot", "2")
    set_up(monkeypatch, "--printer", "AD5X")
    assert b.load_config()["ams_slot"] == 2
    set_up(monkeypatch, "--printer", "Adventurer 5M")
    assert b.load_config()["ams_slot"] == 0
    with pytest.raises(SystemExit, match="no filament slots"):
        set_up(monkeypatch, "--slot", "2")


def test_setup_without_enough_details_saves_nothing(mac, monkeypatch):
    for options in ([], ["--printer", "A1"]):
        with pytest.raises(SystemExit, match="--plate"):
            set_up(monkeypatch, *options)
    assert not b.CONFIG_PATH.exists()


@pytest.mark.parametrize("saved, used", [
    ([], ".vibe_printing.json"),
    ([".bust2bambu.json"], ".bust2bambu.json"),
    ([".bust2bambu.json", ".vibe_printing.json"], ".vibe_printing.json"),
])  # fmt: skip
def test_settings_from_before_the_rename_still_work(tmp_path, saved, used):
    for name in saved:
        (tmp_path / name).write_text("{}")
    env = {k: v for k, v in os.environ.items() if k != "VIBE_PRINTING_CONFIG"}
    env |= {"HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
    code = "import vibe_printing; print(vibe_printing.CONFIG_PATH.name)"
    result = subprocess.run([sys.executable, "-c", code], cwd=b.HERE, env=env, capture_output=True, text=True)
    assert result.stdout.strip() == used, result.stderr
