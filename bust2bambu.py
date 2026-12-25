#!/usr/bin/env python3
"""Photo -> 3D bust -> sliced file -> Bambu printer, over your own network.

Install:  python install.py
Set up:   python bust2bambu.py --setup
Use:      python bust2bambu.py face.jpg            photo (needs a Hunyuan3D server)
          python bust2bambu.py bust.stl            model you already have (.stl .glb .obj .ply)
          python bust2bambu.py bust.gcode.3mf      file that is already sliced
Options:  --height 120   --layer 0.12   --up y   --no-supports
          --dry-run      stop after the preview and slicing, don't contact the printer
          --upload-only  put the file on the printer but don't print

A 3D preview opens in your browser first, and nothing is sent until you say yes. The printer must be in LAN Only mode with
Developer Mode on. Single filament and 0.4 mm nozzle only.
"""

import argparse
import base64
import ftplib
import getpass
import hashlib
import html
import json
import os
import queue
import re
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
import zipfile
from pathlib import Path

CONFIG_PATH = Path(os.environ.get("BUST2BAMBU_CONFIG", Path.home() / ".bust2bambu.json"))
PRINTERS = {  # name -> build height in mm
    "A1": 256, "A1 mini": 180, "P1S": 250, "P2S": 256, "X1": 250, "X1 Carbon": 250, "X1E": 250,
}
PLATES = ["Textured PEI Plate", "High Temp Plate", "Cool Plate", "Engineering Plate"]
PHOTO_TYPES = {".jpg", ".jpeg", ".png", ".webp"}
MODEL_TYPES = {".stl", ".glb", ".obj", ".ply"}
READY_STATES = {"IDLE", "FINISH", "FAILED"}
STARTED_STATES = {"PREPARE", "SLICING", "RUNNING"}


class YeetError(Exception):
    """A problem the user can act on; printed without a traceback."""


# ---------------------------------------------------------------- setup


def choose(question, options):
    for number, option in enumerate(options, 1):
        print(f"  {number}. {option}")
    while True:
        answer = input(f"{question} [1-{len(options)}]: ").strip()
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return options[int(answer) - 1]


def setup():
    print("The IP address, serial number and access code are on the printer's screen, in Settings.")
    slots = ["External spool (no AMS)", "AMS slot 1", "AMS slot 2", "AMS slot 3", "AMS slot 4"]
    config = {
        "printer": choose("Printer", list(PRINTERS)),
        "plate": choose("Build plate fitted", PLATES),
        "ams_slot": slots.index(choose("Filament is in", slots)),
        "ip": input("Printer IP address: ").strip(),
        "serial": input("Printer serial number: ").strip().upper(),
        "access_code": getpass.getpass("LAN access code (hidden): ").strip(),
        "hunyuan_url": input("Hunyuan3D server [http://localhost:8080]: ").strip()
        or "http://localhost:8080",
    }
    # Create it private from the start: it holds the code that controls the printer.
    CONFIG_PATH.unlink(missing_ok=True)
    fd = os.open(CONFIG_PATH, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(config, f, indent=2)
    print(f"Saved to {CONFIG_PATH}")


def load_config():
    try:
        config = json.loads(CONFIG_PATH.read_text())
    except FileNotFoundError:
        raise YeetError("Not set up yet. Run: python bust2bambu.py --setup") from None
    if config.get("printer") not in PRINTERS or config.get("plate") not in PLATES:
        raise YeetError(f"Unknown printer or plate in {CONFIG_PATH}. Run --setup again.")
    return config


# ---------------------------------------------------------------- photo -> model


def photo_to_model(photo, server, out):
    print(f"Making a 3D model from {photo.name}. This can take several minutes...")
    body = json.dumps({"image": base64.b64encode(photo.read_bytes()).decode()}).encode()
    request = urllib.request.Request(
        server.rstrip("/") + "/generate", body, {"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=1800) as response:
            data = response.read()
    except (urllib.error.URLError, TimeoutError) as e:
        raise YeetError(
            f"The Hunyuan3D server at {server} didn't work ({e}). Start it, or make the bust in "
            "MakerLab and pass me the exported STL."
        ) from e
    if data[:4] != b"glTF":
        raise YeetError(f"The Hunyuan3D server didn't return a model: {data[:200]!r}")
    out.write_bytes(data)
    return out


# ---------------------------------------------------------------- model -> printable bust


def prepare_model(source, out, height, max_height, up=None):
    """Stand the bust up, scale it, drop floating specks and cut a flat base."""
    import numpy as np
    import trimesh

    if not 20 <= height <= max_height - 5:
        raise YeetError(f"Height must be between 20 and {max_height - 5} mm for this printer.")
    mesh = trimesh.load(source, force="mesh")
    if not len(mesh.faces):
        raise YeetError(f"{source.name} has no 3D shape in it.")
    mesh.merge_vertices(merge_tex=True, merge_norm=True)

    # GLB files are Y-up by definition; printing files are Z-up.
    if (up or ("y" if source.suffix.lower() == ".glb" else "z")) == "y":
        mesh.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))

    pieces = mesh.split(only_watertight=False)
    if len(pieces) > 1:
        biggest = max(len(p.faces) for p in pieces)
        kept = [p for p in pieces if len(p.faces) >= 0.02 * biggest]
        print(f"Removed {len(pieces) - len(kept)} floating specks.")
        mesh = trimesh.util.concatenate(kept)

    if not mesh.is_watertight:
        trimesh.repair.fill_holes(mesh)
    trimesh.repair.fix_normals(mesh)

    if mesh.is_watertight:
        # AI busts have ragged bottoms. Losing the lowest 3% gives a flat face to stand on.
        bottom, top = mesh.bounds[:, 2]
        mesh = trimesh.intersections.slice_mesh_plane(
            mesh, [0, 0, 1], [0, 0, bottom + 0.03 * (top - bottom)], cap=True, engine="manifold"
        )
    else:
        print("Warning: the model has holes I couldn't close, so I left its base alone.")

    mesh.apply_scale(height / mesh.extents[2])
    mesh.apply_translation([*-mesh.bounds.mean(axis=0)[:2], -mesh.bounds[0][2]])
    mesh.export(out)
    print("Bust size: {:.0f} x {:.0f} x {:.0f} mm".format(*mesh.extents))
    return mesh.is_watertight


# ---------------------------------------------------------------- preview


def show_preview(model, out, title, printer):
    """Write a self-contained 3D viewer page and open it. Works offline; nothing is uploaded."""
    import numpy as np
    import trimesh

    mesh = trimesh.load(model, force="mesh")
    if not len(mesh.faces):
        raise YeetError(f"There's no 3D shape in {model.name} to preview.")
    mesh.merge_vertices()
    low, high = mesh.bounds
    points = mesh.vertices - [*(low + high)[:2] / 2, low[2]]
    data = {
        "points": base64.b64encode(points.astype(np.float32).tobytes()).decode(),
        "faces": base64.b64encode(mesh.faces.astype(np.uint32).tobytes()).decode(),
        "size": mesh.extents.tolist(),
        "plate": 180 if printer == "A1 mini" else 256,
    }
    page = (Path(__file__).resolve().parent / "preview.html").read_text("utf-8")
    page = page.replace("__TITLE__", html.escape(title)).replace("__MESH__", json.dumps(data))
    out.write_text(page, "utf-8")
    opened = webbrowser.open(out.resolve().as_uri())
    print(f"{'Opened the 3D preview' if opened else 'Open this 3D preview in a browser'}: {out}")


def confirm(question):
    return input(f"{question} [y/N]: ").strip().lower() in ("y", "yes")


# ---------------------------------------------------------------- model -> sliced file


def find_slicer():
    names = [shutil.which(n) for n in ("orca-slicer", "OrcaSlicer")]
    candidates = [
        os.environ.get("ORCA_SLICER"),
        *names,
        "/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer",
        r"C:\Program Files\OrcaSlicer\orca-slicer.exe",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    raise YeetError("OrcaSlicer not found. Install it, or set ORCA_SLICER to its full path.")


def find_profiles(slicer):
    real, home = slicer.resolve(), Path.home()
    candidates = [
        os.environ.get("ORCA_PROFILES"),
        real.parent / "resources/profiles/BBL",
        real.parent.parent / "Resources/profiles/BBL",
        real.parent.parent / "share/OrcaSlicer/profiles/BBL",
        # Copies OrcaSlicer makes the first time it is opened.
        home / "Library/Application Support/OrcaSlicer/system/BBL",
        home / ".config/OrcaSlicer/system/BBL",
        Path(os.environ.get("APPDATA", home)) / "OrcaSlicer/system/BBL",
    ]
    for candidate in candidates:
        if candidate and (Path(candidate) / "machine").is_dir():
            return Path(candidate)
    raise YeetError(
        "OrcaSlicer's Bambu presets weren't found. Open OrcaSlicer once and add your printer, "
        "or set ORCA_PROFILES to its profiles/BBL folder."
    )


def find_preset(folder, prefixes, machine):
    """First preset, in order of preference, that OrcaSlicer lists as compatible with the printer."""
    for prefix in prefixes:
        for path in sorted(folder.glob(f"{prefix} @*.json")):
            if machine in (json.loads(path.read_text("utf-8")).get("compatible_printers") or []):
                return path
    raise YeetError(f"No '{prefixes[0]}' preset for {machine}. Update OrcaSlicer.")


def slice_model(model, out, config, layer, supports, repair):
    slicer = find_slicer()
    profiles = find_profiles(slicer)
    machine = f"Bambu Lab {config['printer']} 0.4 nozzle"
    process = find_preset(
        profiles / "process",
        [f"{layer}mm {kind}" for kind in ("Optimal", "Fine", "Standard", "High Quality")],
        machine,
    )
    filament = find_preset(profiles / "filament", ["Bambu PLA Matte"], machine)
    command = [
        slicer, "--load-settings", f"{profiles / 'machine' / (machine + '.json')};{process}",
        "--load-filaments", filament, "--orient", "0", "--arrange", "1",
        # Don't let it turn the bust: the seam goes at the back of the plate, away from the face.
        "--allow-rotations=0", "--align-to-y-axis=0",
        "--curr-bed-type", config["plate"], f"--enable-support={int(supports)}",
        "--support-type", "tree(auto)", "--wall-loops", "3", "--sparse-infill-density", "12%",
        "--seam-position", "back",
        *(["--repair"] if repair else []),
        "--slice", "0", "--outputdir", out.parent, "--export-3mf", out.name, model,
    ]  # fmt: skip
    print(f"Slicing with '{process.stem}' and '{filament.stem}'...")
    out.unlink(missing_ok=True)
    result = subprocess.run([str(c) for c in command], capture_output=True, text=True, timeout=1800)
    if result.returncode or not out.is_file():
        raise YeetError(f"Slicing failed:\n{(result.stdout + result.stderr)[-1500:]}")
    return out


def check_sliced(path, config):
    """Read the settings back out of the file: the wrong printer or plate can damage the machine."""
    try:
        with zipfile.ZipFile(path) as z:
            plates = [n for n in z.namelist() if re.fullmatch(r"Metadata/plate_\d+\.gcode", n)]
            gcode = z.read(plates[0]) if len(plates) == 1 else b""
    except (zipfile.BadZipFile, OSError) as e:
        raise YeetError(f"{path.name} isn't a readable 3MF file ({e}).") from e
    if not gcode:
        raise YeetError(f"{path.name} must contain exactly one sliced plate; found {len(plates)}.")
    text = gcode.decode("utf-8", "replace")
    found = dict(re.findall(r"^; (\w+) = (.*?)\r?$", text, re.M))
    wanted = {
        "printer_model": f"Bambu Lab {config['printer']}",
        "curr_bed_type": config["plate"],
        "nozzle_diameter": "0.4",
    }
    for key, value in wanted.items():
        if found.get(key) != value:
            raise YeetError(
                f"{path.name} was sliced for {key} = {found.get(key)}, but yours is {value}. "
                "Not sending it."
            )
    if len(found.get("filament_type", "").split(";")) != 1:
        raise YeetError(f"{path.name} uses more than one filament, which isn't supported.")
    duration = re.search(r"total estimated time: (.+?)\s*$", text, re.M)
    print(f"Sliced OK. Estimated print time: {duration[1] if duration else 'unknown'}")
    return plates[0], hashlib.md5(gcode).hexdigest().upper()


# ---------------------------------------------------------------- printer


def printer_tls():
    # Bambu printers use self-signed certificates, so there is no authority to check against.
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


class PrinterFTP(ftplib.FTP_TLS):
    """FTPS as Bambu does it: encrypted from the first byte, one TLS session for both channels."""

    _sock = None

    @property
    def sock(self):
        return self._sock

    @sock.setter
    def sock(self, value):
        if value is not None and not isinstance(value, ssl.SSLSocket):
            value = self.context.wrap_socket(value, server_hostname=self.host)
        self._sock = value

    def ntransfercmd(self, cmd, rest=None):
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        return self.context.wrap_socket(
            conn, server_hostname=self.host, session=self.sock.session
        ), size

    def upload(self, path, name):
        self.voidcmd("TYPE I")
        with path.open("rb") as f, self.transfercmd(f"STOR {name}") as conn:
            while block := f.read(65536):
                conn.sendall(block)
            try:
                conn.unwrap()
            except (OSError, ssl.SSLError):
                pass  # Some firmware drops the line instead of saying goodbye; size is checked next.
        self.voidresp()
        if (size := self.size(name)) != path.stat().st_size:
            raise YeetError(f"Upload was cut short ({size} of {path.stat().st_size} bytes).")


def upload(path, config):
    print(f"Uploading {path.name} ({path.stat().st_size / 1e6:.1f} MB)...")
    ftp = PrinterFTP(context=printer_tls(), timeout=60)
    try:
        ftp.connect(config["ip"], config.get("ftp_port", 990))
        ftp.login("bblp", config["access_code"])
        ftp.prot_p()
        ftp.upload(path, path.name)
    except (*ftplib.all_errors, ssl.SSLError) as e:
        raise YeetError(f"Upload failed: {e}") from e
    finally:
        ftp.close()
    print("Uploaded.")


class Printer:
    def __init__(self, config):
        import paho.mqtt.client as mqtt

        self.config = config
        self.state = {}
        self.messages = queue.Queue()
        self.connected = queue.Queue()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self.client.username_pw_set("bblp", config["access_code"])
        self.client.tls_set_context(printer_tls())
        self.client.on_connect = self._on_connect
        self.client.on_message = lambda _c, _u, m: self.messages.put(m.payload)

    def _on_connect(self, client, _userdata, _flags, reason, _properties):
        if not reason.is_failure:
            client.subscribe(f"device/{self.config['serial']}/report")
        self.connected.put(reason)

    def __enter__(self):
        try:
            self.client.connect(self.config["ip"], self.config.get("mqtt_port", 8883), 30)
        except OSError as e:
            raise YeetError(
                f"Can't reach the printer at {self.config['ip']} ({e}). Check it's on, on the same "
                "network, and in LAN Only mode."
            ) from e
        self.client.loop_start()
        try:
            reason = self.connected.get(timeout=15)
        except queue.Empty:
            reason = "no answer"
        if reason == "no answer" or reason.is_failure:
            self.__exit__()
            raise YeetError(f"The printer refused the connection ({reason}). Check the access code.")
        return self

    def __exit__(self, *_):
        self.client.disconnect()
        self.client.loop_stop()

    def send(self, message):
        topic = f"device/{self.config['serial']}/request"
        self.client.publish(topic, json.dumps(message)).wait_for_publish(15)

    def reports(self, seconds):
        """Yield each report as it arrives, folding it into self.state."""
        deadline = time.monotonic() + seconds
        while (left := deadline - time.monotonic()) > 0:
            try:
                report = json.loads(self.messages.get(timeout=left)).get("print")
            except queue.Empty:
                return
            except ValueError:
                continue
            if isinstance(report, dict):
                self.state.update(report)
                yield report

    def check_ready(self):
        self.send({"pushing": {"sequence_id": "0", "command": "pushall"}})
        for _ in self.reports(20):
            if "gcode_state" in self.state:
                break
        else:
            raise YeetError("Connected, but the printer sent no status. Check the serial number.")
        if (state := self.state["gcode_state"]) not in READY_STATES:
            raise YeetError(f"The printer is busy ({state}). Nothing was started.")
        nozzle = str(self.state.get("nozzle_diameter", "0.4"))
        if nozzle != "0.4":
            raise YeetError(f"The printer has a {nozzle} mm nozzle; this tool needs 0.4 mm.")

    def start(self, name, plate_gcode, md5):
        slot = self.config.get("ams_slot", 0)
        old_error = self.state.get("print_error")  # Printers keep repeating the last job's error.
        self.send({"print": {
            "sequence_id": "0", "command": "project_file", "param": plate_gcode,
            "url": f"ftp:///{name}", "file": name, "md5": md5,
            "subtask_name": name.removesuffix(".gcode.3mf"),
            "project_id": "0", "profile_id": "0", "task_id": "0", "subtask_id": "0",
            "bed_type": "auto", "bed_leveling": True, "flow_cali": False, "vibration_cali": True,
            "layer_inspect": False, "timelapse": False,
            "use_ams": slot > 0, "ams_mapping": [slot - 1, -1, -1, -1, -1] if slot else [],
        }})  # fmt: skip
        for report in self.reports(90):
            if report.get("command") == "project_file" and str(report.get("result")).lower() == "fail":
                raise YeetError(f"The printer rejected the print: {report.get('reason', 'no reason')}")
            if report.get("gcode_state") in STARTED_STATES:
                print("The printer has started. Watch the first layer!")
                return
            if report.get("print_error") and report["print_error"] != old_error:
                raise YeetError(f"The printer reported error {report['print_error']:08X}.")
        raise YeetError(
            "The file is on the printer, but it didn't confirm the start. Check its screen before "
            "trying again. If nothing happened, check Developer Mode is on."
        )


# ---------------------------------------------------------------- main


def run(args):
    source = args.file
    if not source.is_file():
        raise YeetError(f"No such file: {source}")
    config = load_config()
    kind = source.suffix.lower()
    already_sliced = source.name.lower().endswith(".gcode.3mf")
    if not already_sliced and kind not in PHOTO_TYPES | MODEL_TYPES:
        raise YeetError(f"I can't use {kind or 'that'} files. Try .jpg, .png, .stl or .glb.")
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", source.name.split(".")[0]).strip("_")[:40] or "bust"
    sliced, work = source, source.resolve().parent / f"{stem}_print"
    preview = work / f"{stem}_preview.html"
    work.mkdir(exist_ok=True)

    if not already_sliced:
        if kind in PHOTO_TYPES:
            source = photo_to_model(source, config["hunyuan_url"], work / f"{stem}.glb")
        model = work / f"{stem}_ready.stl"
        closed = prepare_model(source, model, args.height, PRINTERS[config["printer"]], args.up)
        show_preview(model, preview, stem, config["printer"])
        sliced = work / f"{stem}.gcode.3mf"
        slice_model(model, sliced, config, args.layer, not args.no_supports, repair=not closed)
        plate_gcode, md5 = check_sliced(sliced, config)
    else:
        plate_gcode, md5 = check_sliced(sliced, config)
        show_preview(sliced, preview, stem, config["printer"])
    if args.dry_run:
        print(f"Dry run, nothing sent. Sliced file: {sliced}")
        return
    with Printer(config) as printer:
        printer.check_ready()
        print(f"Printer is ready, set up for the {config['plate']}.")
        question = (
            "Happy with the preview? Send the file without printing it?"
            if args.upload_only
            else "Happy with the preview, plate empty and filament loaded? Start printing?"
        )
        if not confirm(question):
            print("Not started, nothing sent.")
            return
        upload(sliced, config)
        if not args.upload_only:
            printer.start(sliced.name, plate_gcode, md5)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("file", nargs="?", type=Path)
    parser.add_argument("--setup", action="store_true")
    parser.add_argument("--height", type=float, default=120, help="bust height in mm")
    parser.add_argument("--layer", choices=["0.12", "0.16"], default="0.16")
    parser.add_argument("--up", choices=["y", "z"], help="which way is up in the model")
    parser.add_argument("--no-supports", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--upload-only", action="store_true")
    args = parser.parse_args()
    if not args.setup and not args.file:
        parser.error("give me a photo or model, or run --setup")
    try:
        setup() if args.setup else run(args)
    except YeetError as e:
        sys.exit(f"Error: {e}")
    except KeyboardInterrupt:
        sys.exit("\nStopped.")


if __name__ == "__main__":
    main()
