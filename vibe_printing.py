#!/usr/bin/env python3
"""Describe anything -> 3D design -> sliced file -> Bambu or Flashforge printer, over your own network.

Install:  python3 install.py
Set up:   ./vibe --setup
Use:      ./vibe "a hook for my headphones"    describe it, look at it, say what to change
          ./vibe designs/hook.scad             carry on with a design you already have
          ./vibe model.stl                     print a model at its own size (.stl .glb .obj .ply)
          ./vibe file.gcode.3mf                print a file that is already sliced
Busts:    ./vibe photos/                       folder of 40-80 photos of someone (Mac only)
          ./vibe face.jpg                      one photo (needs a Hunyuan3D server)
          ./vibe model.stl --bust              tidy up a model of someone's head
Options:  --dry-run      stop after the preview and slicing, don't contact the printer
          --ai codex     which AI designs it: claude, codex, gemini, or any command that reads a
                         question and prints an answer, like "ollama run qwen3-coder"
          --height 80    scale to this height in mm (busts are 120 unless you say)
          --layer 0.12   finer layers, slower print   --no-supports   --upload-only
          --up y   --turn 90   --cut 20               fix a model that is lying down, facing the
                         wrong way, or needs some percent sliced off the bottom

A 3D preview opens in your browser first, and nothing is sent until you say yes. The printer must be
in LAN Only mode, with Developer Mode on too if it's a Bambu. Single filament and 0.4 mm nozzle only.
"""

import argparse
import base64
import ftplib
import getpass
import hashlib
import html
import http.client
import json
import os
import queue
import re
import shlex
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import webbrowser
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG_PATH = Path(os.environ.get("VIBE_PRINTING_CONFIG", Path.home() / ".vibe_printing.json"))
OLD_CONFIG_PATH = Path.home() / ".bust2bambu.json"  # Settings saved before the tool was renamed.
if not CONFIG_PATH.exists() and OLD_CONFIG_PATH.exists() and "VIBE_PRINTING_CONFIG" not in os.environ:
    CONFIG_PATH = OLD_CONFIG_PATH
PRINTERS = {  # name -> build height in mm
    "A1": 256, "A1 mini": 180, "P1S": 250, "P2S": 256, "X1": 250, "X1 Carbon": 250, "X1E": 250,
    "Adventurer 5M": 220, "Adventurer 5M Pro": 220, "AD5X": 220,
}  # fmt: skip
# The rest are Bambu Lab's. The number is how the printer itself says which model it is.
FLASHFORGE = {"Adventurer 5M": 35, "Adventurer 5M Pro": 36, "AD5X": 38}
ONE_SPOOL = {"Adventurer 5M", "Adventurer 5M Pro"}  # Nothing to switch filament with.
PLATES = ["Textured PEI Plate", "High Temp Plate", "Cool Plate", "Engineering Plate"]
PHOTO_TYPES = {".jpg", ".jpeg", ".png", ".webp"}
SCAN_TYPES = {".jpg", ".jpeg", ".png", ".heic", ".tif", ".tiff"}
MIN_SCAN_PHOTOS = 20
MODEL_TYPES = {".stl", ".glb", ".obj", ".ply"}
# Each of these reads the question from its input and prints the answer. Claude gets no tools and Codex
# can't change anything; Gemini CLI has no equivalent option, so it runs with its own settings.
AIS = {
    "claude": ["claude", "-p", "--tools", "", "--strict-mcp-config", "--no-session-persistence"],
    "codex": ["codex", "exec", "--sandbox", "read-only", "--skip-git-repo-check", "-"],
    "gemini": ["gemini"],
}
DESIGN_TRIES = 4
READY_STATES = {"IDLE", "FINISH", "FAILED"}
STARTED_STATES = {"PREPARE", "SLICING", "RUNNING"}
FLASHFORGE_READY = {"ready", "completed", "cancel"}
FLASHFORGE_STARTED = {"heating", "calibrate_doing", "printing"}


class YeetError(Exception):
    """A problem the user can act on; printed without a traceback."""


class NoAnswer(YeetError):
    """The printer didn't reply, so it may or may not have done what it was asked."""


def maker(printer):
    return "Flashforge" if printer in FLASHFORGE else "Bambu Lab"


# ---------------------------------------------------------------- setup


def choose(question, options):
    for number, option in enumerate(options, 1):
        print(f"  {number}. {option}")
    while True:
        answer = input(f"{question} [1-{len(options)}]: ").strip()
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return options[int(answer) - 1]


SLOTS = ["External spool (no AMS)", "AMS slot 1", "AMS slot 2", "AMS slot 3", "AMS slot 4"]
AD5X_SLOTS = ["External spool", "Slot 1", "Slot 2", "Slot 3", "Slot 4"]


def ask_slot(printer):
    if printer in ONE_SPOOL:
        return 0
    slots = AD5X_SLOTS if printer in FLASHFORGE else SLOTS
    return slots.index(choose("Filament is in", slots))


def ask_setup():
    print("The IP address, serial number and access code are on the printer's screen, in Settings.")
    print("If you don't have them yet, press Enter to skip. You can still design and preview.")
    return {
        "printer": (printer := choose("Printer", list(PRINTERS))),
        "plate": choose("Build plate fitted", PLATES),
        "ams_slot": ask_slot(printer),
        "ip": input("Printer IP address: ").strip(),
        "serial": input("Printer serial number: ").strip().upper(),
        "access_code": getpass.getpass("LAN access code (hidden): ").strip(),
        "hunyuan_url": input("Hunyuan3D server, only for busts from one photo (Enter to skip): ")
        .strip() or "http://localhost:8080",
        "ai": input("AI to design with (Enter to use Claude, Codex or Gemini, if installed): ").strip(),
    }  # fmt: skip


def ask_access_code():
    """Ask in a Mac window, so the code never passes through a chat with an AI."""
    if sys.platform != "darwin":
        raise YeetError("Run --setup in a terminal to enter the access code.")
    window = (
        'display dialog "Type your printer\'s LAN access code. It is saved on this Mac only." '
        'with title "Printer setup" default answer "" with hidden answer'
    )
    try:
        result = subprocess.run(
            ["osascript", "-e", f"text returned of ({window})"],
            capture_output=True, encoding="utf-8", timeout=300,
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        raise YeetError("Nobody typed the access code, so nothing was saved.") from None
    if result.returncode or not result.stdout.strip():
        raise YeetError("No access code was entered, so nothing was saved.")
    return result.stdout.strip()


def setup(args):
    given = {
        "printer": args.printer, "plate": args.plate, "ams_slot": args.slot, "ip": args.ip,
        "serial": args.serial and args.serial.strip().upper(), "ai": args.ai,
    }  # fmt: skip
    given = {key: value for key, value in given.items() if value is not None}
    if given or args.new_code:
        # Set up from options (by a coding agent, say). Whatever isn't given stays as it was.
        old = json.loads(CONFIG_PATH.read_text()) if CONFIG_PATH.exists() else {}
        config = {"ams_slot": 0, "hunyuan_url": "http://localhost:8080", **old, **given}
        if missing := [f"--{key}" for key in ("printer", "plate") if key not in config]:
            raise YeetError(f"Also needed: {' and '.join(missing)}.")
        if config["printer"] in ONE_SPOOL:
            if args.slot:
                raise YeetError(f"The {config['printer']} has no filament slots, so use --slot 0.")
            config["ams_slot"] = 0  # Whatever the last printer used.
        if args.new_code or (config.get("ip") and not config.get("access_code")):
            config["access_code"] = ask_access_code()
    elif sys.stdin.isatty():
        config = ask_setup()
    else:
        raise YeetError("Give the details as options, e.g. --setup --printer A1 --plate ...")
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
        raise YeetError("Not set up yet. Run: ./vibe --setup") from None
    if config.get("printer") not in PRINTERS or config.get("plate") not in PLATES:
        raise YeetError(f"Unknown printer or plate in {CONFIG_PATH}. Run --setup again.")
    return config


# ---------------------------------------------------------------- words -> design


def find_ai(wanted=None):
    """The command to send design questions to."""
    if wanted:
        command = AIS.get(wanted) or shlex.split(wanted)
    else:
        command = next((c for c in AIS.values() if shutil.which(c[0])), None)
    if not command:
        raise YeetError(
            "I need an AI to design with. Install Claude Code (https://claude.com/claude-code), "
            "Codex or Gemini CLI and sign in, or name another with --ai."
        )
    program = shutil.which(command[0])
    if not program:
        raise YeetError(f"'{command[0]}' isn't installed, so I can't design with it.")
    return [program, *command[1:]]


def ask_ai(command, question):
    # An empty folder, so that coding tools don't pick up instructions from whatever is nearby.
    with tempfile.TemporaryDirectory() as folder:
        try:
            result = subprocess.run(
                command, input=question, capture_output=True, encoding="utf-8", errors="replace",
                cwd=folder, timeout=900,
            )  # fmt: skip
        except subprocess.TimeoutExpired:
            raise YeetError("The AI took more than 15 minutes, so I gave up on it.") from None
    if result.returncode:
        problem = (result.stderr.strip() or result.stdout.strip())[-800:]
        raise YeetError(f"The AI didn't answer. It said:\n{problem}")
    return result.stdout


def find_openscad():
    candidates = [
        os.environ.get("OPENSCAD"),
        "/Applications/OpenSCAD.app/Contents/MacOS/OpenSCAD",
        shutil.which("openscad"),
        r"C:\Program Files\OpenSCAD (Nightly)\openscad.exe",
        r"C:\Program Files\OpenSCAD\openscad.exe",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    raise YeetError(
        "OpenSCAD not found. Install the development snapshot from "
        "https://openscad.org/downloads.html#snapshots, or set OPENSCAD to its full path."
    )


def compile_design(design, out):
    """OpenSCAD file -> STL. Returns what went wrong, as OpenSCAD puts it, or nothing."""
    out.unlink(missing_ok=True)
    command = [
        find_openscad(), "--backend=manifold", "--export-format=binstl", "-o", out.resolve(),
        design.name,
    ]  # fmt: skip
    try:
        result = subprocess.run(
            [str(c) for c in command], cwd=design.parent, capture_output=True, encoding="utf-8",
            errors="replace", timeout=180,
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        return ["It took more than 3 minutes to build. Use simpler shapes or a lower $fn."]
    if "unrecognised option" in result.stderr:
        raise YeetError(
            "Your OpenSCAD is too old. Install the development snapshot from "
            "https://openscad.org/downloads.html#snapshots"
        )
    wrong = r"(ERROR|WARNING|TRACE|Can't parse|Current top level object)"
    problems = [line for line in result.stderr.splitlines() if re.match(wrong, line)][:15]
    if not out.is_file() or not out.stat().st_size:
        out.unlink(missing_ok=True)
        return problems or [f"OpenSCAD failed: {result.stderr[-500:]}"]
    return problems


def check_shape(model, printer):
    """Things OpenSCAD is happy with but the printer won't be."""
    import trimesh

    mesh = trimesh.load(model, force="mesh")
    room = (plate_size(printer) - 10, plate_size(printer) - 10, PRINTERS[printer] - 5)
    size = "{:.1f} x {:.1f} x {:.1f} mm".format(*mesh.extents)
    problems = []
    if any(mesh.extents > room):
        problems.append(f"It is {size}, but only {room[0]} x {room[1]} x {room[2]} mm fits.")
    if max(mesh.extents) < 5:
        problems.append(f"It is only {size}. Units are millimetres.")
    # An enclosed hollow also counts as a separate surface, but has negative volume.
    pieces = [p for p in mesh.split(only_watertight=False) if p.volume > 0]
    floating = [p for p in pieces if p.bounds[0][2] > mesh.bounds[0][2] + 0.05]
    if floating:
        where = "; ".join(
            "one centred on ({:.0f}, {:.0f}, {:.0f})".format(*p.bounds.mean(axis=0))
            for p in floating[:5]
        )
        problems.append(
            f"{len(floating)} of its {len(pieces)} pieces float above the plate without touching "
            f"anything: {where}. Join them on, or lay them flat on z = 0."
        )
    return problems


def read_reply(reply):
    """Split an AI's answer into its explanation and its design."""
    blocks = re.findall(r"```[^\n]*\n(.*?)```", reply, re.S)
    words = re.sub(r"```.*?```", "", reply, flags=re.S).strip()
    return words, max(blocks, key=len).strip() + "\n" if blocks else None


def check_code(code):
    # OpenSCAD can read other files on the computer. A design from an AI never needs to.
    plain = re.sub(
        r'"(\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/', lambda m: '""' if m[0][0] == '"' else " ", code, flags=re.S
    )
    if re.search(r"\b(include|use)\s*<|\b(import|surface)\s*\(", plain):
        return ["include, use, import and surface aren't allowed. Use plain OpenSCAD shapes."]
    return []


def make_design(request, design, model, ai, printer, change=None):
    """Have the AI write (or change) the design, sending back whatever is wrong with it until it
    works. Leaves the design and its model untouched if it never does."""
    room, tall = plate_size(printer) - 10, PRINTERS[printer] - 5
    question = [
        (HERE / "design_guide.md").read_text("utf-8"),
        f"The build volume is {room} x {room} x {tall} mm.",
        f"# Request\n\n{request}",
    ]
    if change:
        question += [
            f"# The design so far\n\n```scad\n{design.read_text('utf-8')}```",
            f"# Change it like this, and keep the rest as it is\n\n{change}",
        ]
    question.append(
        "Reply with one or two sentences, then the whole OpenSCAD file in a single ```scad block. "
        "Don't use any tools."
    )
    draft = design.with_name(f".{design.stem}_draft.scad")
    built = model.with_name(f".{model.stem}_draft.stl")
    best = None
    try:
        print("Designing it. This can take a few minutes...", flush=True)
        for attempt in range(DESIGN_TRIES):
            try:
                words, code = read_reply(ask_ai(ai, "\n\n".join(question)))
            except YeetError:
                if best:  # An earlier try is usable, so don't lose it.
                    break
                raise
            if not code:
                problems = ["There was no ```scad block in the reply."]
            elif not (problems := check_code(code)):
                draft.write_text(code, "utf-8")
                problems = compile_design(draft, built)
                if built.is_file():
                    problems += check_shape(built, printer)
                    if best is None or len(problems) <= len(best[3]):
                        best = (words, code, built.read_bytes(), problems)
            if not problems:
                break
            if attempt < DESIGN_TRIES - 1:
                print("That one had a mistake in it, trying again...", flush=True)
                question[4 if not change else 6:] = [
                    f"# Your last attempt\n\n```scad\n{code}```" if code else "",
                    "# What was wrong with it\n\n" + "\n".join(problems),
                    "Fix that and reply in the same way, with the whole file.",
                ]
    finally:
        draft.unlink(missing_ok=True)
        built.unlink(missing_ok=True)
    if not best:
        raise YeetError(
            "The AI couldn't make a design that works. Try describing it more simply. The last "
            "problem was:\n" + "\n".join(problems)
        )
    words, code, shape, problems = best
    design.write_text(code, "utf-8")
    model.write_bytes(shape)
    if words:
        print(f"\n{words}\n")
    for problem in problems:
        print(f"Warning: {problem}")


def name_design(request):
    """A file name from the description that isn't taken yet."""
    skip = {"a", "an", "the", "my", "me", "for", "to", "of", "with", "that", "and", "make", "i",
            "want", "please", "some", "it", "is", "in", "on", "looks", "like", "which", "about"}  # fmt: skip
    words = [w for w in re.findall(r"[a-z0-9]+", request.lower()) if w not in skip]
    name = "_".join(words[:4])[:40] or "design"
    folder = HERE / "designs"
    folder.mkdir(exist_ok=True)
    number, design = 1, folder / f"{name}.scad"
    while design.exists():
        number += 1
        design = folder / f"{name}_{number}.scad"
    return design


def refine(request, design, model, wanted_ai, printer, show):
    """Show the design and keep changing it until the person likes it."""
    older, shown = [], show()
    while True:
        change = input("\nWhat should I change? (Enter if you like it, 'undo' to go back): ").strip()
        if not change:
            return shown
        before = design.read_text("utf-8"), model.read_bytes()
        if change.lower() == "undo":
            if not older:
                print("There's nothing to undo.")
                continue
            code, shape = older.pop()
            design.write_text(code, "utf-8")
            model.write_bytes(shape)
        else:
            try:
                make_design(request, design, model, find_ai(wanted_ai), printer, change)
                shown = show()
            except YeetError as e:
                design.write_text(before[0], "utf-8")
                model.write_bytes(before[1])
                print(f"{e}\nYour design hasn't changed.")
                continue
            older.append(before)
            continue
        shown = show()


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
    except (OSError, http.client.HTTPException) as e:
        raise YeetError(
            f"The Hunyuan3D server at {server} didn't work ({e}). Start it, or make the bust in "
            "MakerLab and pass me the exported STL with --bust."
        ) from e
    if data[:4] != b"glTF":
        raise YeetError(f"The Hunyuan3D server didn't return a model: {data[:200]!r}")
    out.write_bytes(data)
    return out


def scan_to_model(photos, out):
    """Many photos -> model, with the Object Capture engine built into macOS."""
    if sys.platform != "darwin":
        raise YeetError("Scanning from a folder of photos only works on a Mac.")
    count = sum(p.suffix.lower() in SCAN_TYPES for p in photos.iterdir())
    if count < MIN_SCAN_PHOTOS:
        raise YeetError(
            f"Found {count} photos in {photos}. A scan needs at least {MIN_SCAN_PHOTOS}, "
            "and 40-80 works best."
        )
    if subprocess.run(["xcode-select", "-p"], capture_output=True).returncode:
        raise YeetError(
            "Apple's command line tools are missing. Run: xcode-select --install  "
            "then try again once they've installed."
        )
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.obj"):
        old.unlink()
    with tempfile.TemporaryDirectory() as folder:
        program = Path(folder) / "scan"
        source = HERE / "scan.swift"
        built = subprocess.run(
            ["xcrun", "swiftc", "-O", source, "-o", program], capture_output=True, text=True
        )
        if built.returncode:
            raise YeetError(f"Couldn't build the scanner:\n{built.stderr[-2000:]}")
        print(f"Building a 3D model from {count} photos. This can take a while...", flush=True)
        if subprocess.run([program, photos, out]).returncode:
            raise YeetError("The scan didn't work. See the message above.")
    models = sorted(out.glob("*.obj"))
    if not models:
        raise YeetError(f"The scan finished, but there's no .obj file in {out}.")
    print(f"To change the bust without scanning again, use this file with --bust --up y: {models[0]}")
    return models[0]


# ---------------------------------------------------------------- model -> printable model


def plate_size(printer):
    return 180 if printer == "A1 mini" else 220 if printer in FLASHFORGE else 256


def prepare_model(source, out, printer, height=None, up=None, cut=0, turn=0, tidy=False):
    """Stand a model up on the plate. Tidying (for busts) also drops specks and closes holes."""
    import numpy as np
    import trimesh

    tallest = PRINTERS[printer] - 5
    if height is not None and not 2 <= height <= tallest:
        raise YeetError(f"Height must be between 2 and {tallest} mm for this printer.")
    if not 0 <= cut <= 80:
        raise YeetError("--cut must be between 0 and 80 percent.")
    try:
        mesh = trimesh.load(source, force="mesh")
    except Exception as e:  # Each format fails in its own way on a damaged file.
        raise YeetError(f"I can't read {source.name}. It may be damaged or cut short.") from e
    if not len(mesh.faces):
        raise YeetError(f"{source.name} has no 3D shape in it.")
    mesh.merge_vertices(merge_tex=True, merge_norm=True)

    # GLB files are Y-up by definition; printing files are Z-up.
    if (up or ("y" if source.suffix.lower() == ".glb" else "z")) == "y":
        mesh.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))
    mesh.apply_transform(trimesh.transformations.rotation_matrix(np.radians(turn), [0, 0, 1]))

    pieces = mesh.split(only_watertight=False) if tidy else []
    if len(pieces) > 1:
        biggest = max(len(p.faces) for p in pieces)
        kept = [p for p in pieces if len(p.faces) >= 0.02 * biggest]
        print(f"Removed {len(pieces) - len(kept)} floating specks.")
        mesh = trimesh.util.concatenate(kept)

    if tidy and not mesh.is_watertight:
        mesh = close_holes(mesh)
    if tidy:
        trimesh.repair.fix_normals(mesh)

    if cut and mesh.is_watertight:
        # AI busts have ragged bottoms. Losing the lowest few percent gives a flat face to stand on.
        bottom, top = mesh.bounds[:, 2]
        mesh = trimesh.intersections.slice_mesh_plane(
            mesh,
            [0, 0, 1],
            [0, 0, bottom + cut / 100 * (top - bottom)],
            cap=True,
            engine="manifold",
        )
    elif cut:
        print("Warning: the model has holes I couldn't close, so I left its base alone.")

    if height:
        mesh.apply_scale(height / mesh.extents[2])
    if max(mesh.extents) < 5:
        raise YeetError(
            f"{source.name} is only {max(mesh.extents):.2g} mm across, so it probably isn't in "
            "millimetres. Add --height with the height you want, e.g. --height 80."
        )
    room = plate_size(printer) - 10
    if max(mesh.extents[:2]) > room or mesh.extents[2] > tallest:
        raise YeetError(
            "It's {:.0f} x {:.0f} x {:.0f} mm, which is too big. ".format(*mesh.extents)
            + f"The {printer} has room for {room} x {room} x {tallest} mm."
        )
    mesh.apply_translation([*-mesh.bounds.mean(axis=0)[:2], -mesh.bounds[0][2]])
    mesh.export(out)
    print("Size: {:.0f} x {:.0f} x {:.0f} mm".format(*mesh.extents))
    return mesh.is_watertight


def close_holes(mesh):
    """Scans are open underneath, and AI models often have gaps. Printing needs a closed shape."""
    import numpy as np
    import pymeshfix
    import trimesh

    points, faces = pymeshfix.clean_from_arrays(
        np.ascontiguousarray(mesh.vertices, np.float64), np.ascontiguousarray(mesh.faces, np.int32)
    )
    fixed = trimesh.Trimesh(points, faces)
    # If the repair lost a real part of the model, keep the original.
    if not len(faces) or any(fixed.extents < 0.9 * mesh.extents) or not fixed.is_watertight:
        return mesh
    print("Closed the holes in the model.")
    return fixed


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
    size = mesh.extents.tolist()
    if len(mesh.faces) < 200_000:
        mesh = trimesh.graph.smooth_shade(mesh, angle=np.radians(35))  # Keep sharp edges sharp.
    points = mesh.vertices - [*(low + high)[:2] / 2, low[2]]
    data = {
        "points": base64.b64encode(points.astype(np.float32).tobytes()).decode(),
        "faces": base64.b64encode(mesh.faces.astype(np.uint32).tobytes()).decode(),
        "size": size,
        "plate": plate_size(printer),
    }
    page = (HERE / "preview.html").read_text("utf-8")
    page = page.replace("__TITLE__", html.escape(title)).replace("__MESH__", json.dumps(data))
    out.write_text(page, "utf-8")
    opened = webbrowser.open(out.resolve().as_uri())
    print(f"{'Opened the 3D preview' if opened else 'Open this 3D preview in a browser'}: {out}")


def confirm(question):
    try:
        return input(f"{question} [y/N]: ").strip().lower() in ("y", "yes")
    except EOFError:  # Nobody is there to answer.
        print()
        return False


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


def find_profiles(slicer, printer="A1"):
    real, home = slicer.resolve(), Path.home()
    folder = "Flashforge" if printer in FLASHFORGE else "BBL"
    chosen = os.environ.get("ORCA_PROFILES")
    candidates = [
        # It names the Bambu folder. The Flashforge one is next to it.
        chosen and (Path(chosen).with_name(folder) if printer in FLASHFORGE else chosen),
        real.parent / "resources/profiles" / folder,
        real.parent.parent / "Resources/profiles" / folder,
        real.parent.parent / "share/OrcaSlicer/profiles" / folder,
        # Copies OrcaSlicer makes the first time it is opened.
        home / "Library/Application Support/OrcaSlicer/system" / folder,
        home / ".config/OrcaSlicer/system" / folder,
        Path(os.environ.get("APPDATA", home)) / "OrcaSlicer/system" / folder,
        # Fetched by install.py, because newer versions of the app pack theirs into one unreadable file.
        HERE / ".orca" / folder,
    ]
    for candidate in candidates:
        if candidate and (Path(candidate) / "machine").is_dir():
            return Path(candidate)
    raise YeetError(
        f"OrcaSlicer's {maker(printer)} presets weren't found. Run install.py again to download them, "
        "or set ORCA_PROFILES to its profiles/BBL folder."
    )


def find_preset(folder, prefixes, machine):
    """First preset, in order of preference, that OrcaSlicer lists as compatible with the printer."""
    for prefix in prefixes:
        for path in sorted([*folder.glob(f"{prefix}.json"), *folder.glob(f"{prefix} @*.json")]):
            if machine in (json.loads(path.read_text("utf-8")).get("compatible_printers") or []):
                return path
    raise YeetError(f"No '{prefixes[0]}' preset for {machine}. Update OrcaSlicer.")


def slice_model(model, out, config, layer, supports, repair, bust=False):
    slicer = find_slicer()
    printer = config["printer"]
    profiles = find_profiles(slicer, printer)
    machine = f"{maker(printer)} {printer} 0.4 {'Nozzle' if printer in ONE_SPOOL else 'nozzle'}"
    kinds = [f"{layer}mm {kind}" for kind in ("Optimal", "Fine", "Standard", "High Quality")]
    if printer in FLASHFORGE:
        kinds.append("0.20mm Standard")  # They don't have a preset for every layer height.
    process = find_preset(profiles / "process", kinds, machine)
    plastic = f"{'Flashforge' if printer in FLASHFORGE else 'Bambu'} PLA {'Matte' if bust else 'Basic'}"
    filament = find_preset(profiles / "filament", [plastic], machine)
    command = [
        slicer, "--load-settings", f"{profiles / 'machine' / (machine + '.json')};{process}",
        "--load-filaments", filament, "--orient", "0", "--arrange", "1",
        # Don't let it turn the model: a bust's seam goes at the back, away from the face.
        "--allow-rotations=0", "--align-to-y-axis=0",
        "--curr-bed-type", config["plate"], f"--enable-support={int(supports)}",
        "--support-type", "tree(auto)", "--wall-loops", "3",
        "--sparse-infill-density", "12%" if bust else "15%",
        "--seam-position", "back" if bust else "aligned",
        *([] if process.stem.startswith(layer) else ["--layer-height", layer]),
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
        "printer_model": f"{maker(config['printer'])} {config['printer']}",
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
    duration = re.search(r"(?:total estimated time:|estimated printing time.*? =) (.+?)\s*$", text, re.M)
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
    if config["printer"] in FLASHFORGE:
        FlashforgePrinter(config).upload(path)
        print("Uploaded.")
        return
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
        self.state, self.messages = {}, queue.Queue()  # Forget anything from before now.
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


class FlashforgePrinter:
    """Flashforge's own local interface, the one OrcaSlicer uses: plain HTTP, one request at a time."""

    def __init__(self, config):
        self.config = config
        self.spool = None  # What the printer says is in the chosen slot.

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def post(self, path, body, headers, timeout):
        # Not urllib, which changes the capitals in header names like serialNumber.
        address = self.config["ip"]
        link = http.client.HTTPConnection(address, self.config.get("http_port", 8898), timeout=timeout)
        try:
            link.request("POST", f"/{path}", body, headers)
            reply = link.getresponse().read()
        except (OSError, http.client.HTTPException) as e:
            raise NoAnswer(
                f"Can't reach the printer at {address} ({e}). Check it's on, on the same network, "
                "and in LAN Only mode."
            ) from e
        finally:
            link.close()
        try:
            answer = json.loads(reply)
            code = int(answer["code"])
        except (ValueError, KeyError, TypeError):
            raise YeetError(f"The printer sent an answer I don't understand: {reply[:200]!r}") from None
        if code:
            said = str(answer.get("message", ""))
            advice = {
                -2: "Turn on LAN Only mode on the printer.",
                1: "Check the serial number." if "SN" in said else "Check the access code.",
                2: "It's busy. If its screen still shows the last print, close that first.",
            }.get(code, "Nothing was started.")
            raise YeetError(f"The printer said no ({said or code}). {advice}")
        return answer

    def ask(self, path, **details):
        who = {"serialNumber": self.config["serial"], "checkCode": self.config["access_code"]}
        body = json.dumps({**who, **details}).encode()
        return self.post(path, body, {"Content-Type": "application/json"}, 20)

    def detail(self):
        detail = self.ask("detail").get("detail")
        if not isinstance(detail, dict) or not detail.get("status"):
            raise YeetError("Connected, but the printer sent no status.")
        return detail

    def check_ready(self):
        detail, printer = self.detail(), self.config["printer"]
        # The models put (0, 0) in different places, so the wrong one's file could crash the head.
        if (model := detail.get("pid")) is not None:
            model = int(model, 16) if isinstance(model, str) else model
            if model != FLASHFORGE[printer]:
                name = next((n for n, number in FLASHFORGE.items() if number == model), "a different model")
                raise YeetError(f"Your setup says {printer}, but this printer is {name}. Run --setup again.")
        if (state := str(detail["status"]).lower()) not in FLASHFORGE_READY:
            error = f", error {detail['errorCode']}" if detail.get("errorCode") else ""
            raise YeetError(f"The printer is busy ({state}{error}). Nothing was started.")
        nozzle = re.search(r"\d*\.\d+", str(detail.get("nozzleModel") or ""))
        if nozzle and float(nozzle[0]) != 0.4:
            raise YeetError(f"The printer has a {nozzle[0]} mm nozzle; this tool needs 0.4 mm.")
        if slot := self.config.get("ams_slot", 0):
            self.spool = self.find_spool(detail, slot)

    def find_spool(self, detail, slot):
        spools = (detail.get("matlStationInfo") or {}).get("slotInfos") or []
        spool = next((s for s in spools if str(s.get("slotId")) == str(slot)), None)
        if not spool or str(spool.get("hasFilament")).lower() not in ("true", "1"):
            raise YeetError(f"The printer says slot {slot} is empty. Load it, or change --slot in --setup.")
        plastic = str(spool.get("materialName") or "PLA")
        if "PLA" not in plastic.upper() and plastic.upper() != "SILK":
            raise YeetError(f"The printer says slot {slot} holds {plastic}, but this tool only prints PLA.")
        colour = str(spool.get("materialColor") or "")
        colour = colour if re.fullmatch(r"#[0-9A-Fa-f]{6}", colour) else "#FFFFFF"
        return {
            "toolId": 0, "slotId": slot, "materialName": plastic,
            "toolMaterialColor": colour, "slotMaterialColor": colour,
        }  # fmt: skip

    @staticmethod
    def file_name(name):
        return re.sub(r"[^A-Za-z0-9_.-]+", "_", name)

    def upload(self, path):
        data, edge = path.read_bytes(), f"vibe{os.urandom(16).hex()}"
        form = (
            f'--{edge}\r\nContent-Disposition: form-data; name="gcodeFile"; '
            f'filename="{self.file_name(path.name)}"\r\nContent-Type: application/octet-stream\r\n\r\n'
        )
        # Only send it. Starting is separate, so the printer can be checked in between.
        self.post("uploadGcode", form.encode() + data + f"\r\n--{edge}--\r\n".encode(), {
            "serialNumber": self.config["serial"], "checkCode": self.config["access_code"],
            "fileSize": str(len(data)), "printNow": "false", "levelingBeforePrint": "false",
            "Content-Type": f"multipart/form-data; boundary={edge}",
        }, 300)  # fmt: skip

    def start(self, name, _plate_gcode, _md5):
        job = {"fileName": self.file_name(name), "levelingBeforePrint": True}
        if self.config["printer"] not in ONE_SPOOL:
            spools = [self.spool] if self.spool else []
            job |= {
                "firstLayerInspection": False, "flowCalibration": False, "timeLapseVideo": False,
                "useMatlStation": bool(spools), "gcodeToolCnt": len(spools), "materialMappings": spools,
            }  # fmt: skip
        deadline = time.monotonic() + 90
        try:
            self.ask("printGcode", **job)
        except NoAnswer:
            pass  # It may have started anyway, so look rather than ask twice.
        while time.monotonic() < deadline:
            try:
                detail = self.detail()
            except NoAnswer:
                detail = {}
            state = str(detail.get("status", "")).lower()
            if state in FLASHFORGE_STARTED:
                print("The printer has started. Watch the first layer!")
                return
            if state == "error":
                raise YeetError(f"The printer reported error {detail.get('errorCode') or 'unknown'}.")
            time.sleep(2)
        raise YeetError(
            "The file is on the printer, but it didn't confirm the start. Check its screen before "
            "trying again."
        )


# ---------------------------------------------------------------- main


def run(args):
    config = load_config()
    printer, wanted_ai = config["printer"], args.ai or config.get("ai")
    request = " ".join(args.what).strip()
    source = Path(request).expanduser()
    try:
        exists = source.exists()
    except OSError:  # A long description isn't a valid file name.
        exists = False
    if exists:
        source = source.resolve()
    elif len(args.what) == 1 and re.fullmatch(r"\S*[/\\]\S*|\S+\.\w{2,4}", request):
        raise YeetError(f"No such file or folder: {request}")
    else:
        ai = find_ai(wanted_ai)
        find_openscad()
        source = name_design(request)

    kind = source.suffix.lower()
    already_sliced = source.name.lower().endswith(".gcode.3mf")
    if exists and not source.is_dir() and not already_sliced:
        if kind not in PHOTO_TYPES | MODEL_TYPES | {".scad"}:
            raise YeetError(f"I can't use {kind or 'that'} files. Try .scad, .stl, .glb or .jpg.")
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", source.name.split(".")[0]).strip("_")[:40] or "model"
    sliced, work = source, source.parent / f"{stem}_print"
    preview = work / f"{stem}_preview.html"
    work.mkdir(exist_ok=True)

    if not already_sliced:
        ready, up = work / f"{stem}_ready.stl", args.up
        bust = args.bust or source.is_dir() or kind in PHOTO_TYPES
        height, cut = args.height, args.cut
        if bust:
            height, cut = height or 120, 3 if cut is None else cut
        model = source
        if source.is_dir():
            model, up = scan_to_model(source, work / "scan"), up or "y"
        elif kind in PHOTO_TYPES:
            model = photo_to_model(source, config["hunyuan_url"], work / f"{stem}.glb")
        elif kind == ".scad":
            model = work / f"{stem}.stl"
            if not exists:
                try:
                    make_design(request, source, model, ai, printer)
                except BaseException:
                    if not any(work.iterdir()):
                        work.rmdir()
                    raise
                print(f"Design saved: {source}")
            else:
                problems = compile_design(source, model)
                if not model.is_file():
                    raise YeetError(f"{source.name} doesn't work:\n" + "\n".join(problems))
                for problem in problems + check_shape(model, printer):
                    print(f"Warning: {problem}")

        def show():
            closed = prepare_model(model, ready, printer, height, up, cut or 0, args.turn, bust)
            show_preview(ready, preview, stem, printer)
            return closed

        if kind == ".scad" and sys.stdin.isatty():
            words = f"An existing design called {stem}." if exists else request
            closed = refine(words, source, model, wanted_ai, printer, show)
        else:
            closed = show()
        sliced = work / f"{stem}.gcode.3mf"
        layer = args.layer or ("0.16" if bust else "0.20")
        slice_model(ready, sliced, config, layer, not args.no_supports, not closed, bust)
        plate_gcode, md5 = check_sliced(sliced, config)
    else:
        plate_gcode, md5 = check_sliced(sliced, config)
        try:
            show_preview(sliced, preview, stem, printer)
        except (KeyError, YeetError):  # Slicers leave the model out of files made only for printing.
            print("Warning: no 3D model in this file, so no preview. Check it in your slicer first.")
    if args.dry_run:
        print(f"Dry run, nothing sent. Sliced file: {sliced}")
        return
    if not (config.get("ip") and config.get("serial") and config.get("access_code")):
        raise YeetError(f"I don't have your printer's details. Run: ./vibe --setup\nSaved: {sliced}")
    connect = FlashforgePrinter if printer in FLASHFORGE else Printer
    with connect(config) as printer:
        printer.check_ready()
        print(f"Printer is ready, set up for the {config['plate']}.")
        question = (
            "Happy with the preview? Send the file without printing it?"
            if args.upload_only
            else "Happy with the preview, plate empty and filament loaded? Start printing?"
        )
        if not args.yes and not confirm(question):
            print("Not started, nothing sent.")
            return
        upload(sliced, config)
        if not args.upload_only:
            printer.check_ready()  # The question may have been on screen for a while.
            printer.start(sliced.name, plate_gcode, md5)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("what", nargs="*", help="a description, or a file or folder")
    parser.add_argument("--setup", action="store_true")
    parser.add_argument("--ai", help="which AI designs it")
    parser.add_argument("--bust", action="store_true", help="the model is someone's head")
    parser.add_argument("--height", type=float, help="scale to this height in mm")
    parser.add_argument("--layer", choices=["0.12", "0.16", "0.20"])
    parser.add_argument("--up", choices=["y", "z"], help="which way is up in the model")
    parser.add_argument("--cut", type=float, help="percent to slice off the bottom")
    parser.add_argument("--turn", type=float, default=0, help="degrees to turn the model")
    parser.add_argument("--no-supports", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--upload-only", action="store_true")
    parser.add_argument("--yes", action="store_true", help="print without asking again")
    details = parser.add_argument_group("setting up without questions (with --setup)")
    details.add_argument("--printer", choices=list(PRINTERS))
    details.add_argument("--plate", choices=PLATES)
    details.add_argument("--slot", type=int, choices=range(5), help="filament slot (AMS or AD5X), 0 for a single spool")
    details.add_argument("--ip")
    details.add_argument("--serial")
    details.add_argument("--new-code", action="store_true", help="ask for the access code again")
    args = parser.parse_args()
    try:
        if not args.setup and not args.what:
            args.what = [input("What do you want to make? ").strip()]
            if not args.what[0]:
                sys.exit("Nothing to do.")
        setup(args) if args.setup else run(args)
    except YeetError as e:
        sys.exit(f"Error: {e}")
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nStopped.")


if __name__ == "__main__":
    main()
