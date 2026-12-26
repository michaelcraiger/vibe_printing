# vibe_printing

Describe an object, and print it on your Bambu Lab printer.

```
./vibe "a hook that screws under my desk for my headphones"
```

An AI designs it, you see it in 3D, and you say what to change ("make it wider", "add my name") until you
like it. Then it's sliced with OrcaSlicer and sent to the printer over your own network. Nothing is sent
until you say yes. It can also print models you already have, and make busts of people from photos.

![The 3D preview, showing a phone stand shaped like a sleeping cat](docs/preview.png)

## Without the terminal

Open this folder as a **local** session in the Claude Code desktop app (a cloud session can't reach your
printer), and say what you want. Claude does the setup, designs the object, opens the preview, changes it
as you ask, and starts the print once you've said yes. `AGENTS.md` tells it how, so other coding agents
work too.

The rest of this page is for using it from the terminal.

## Before you rely on it

This has made **one real print so far**, on an A1: a small model of Castle Leslie
(`designs/castle_leslie.scad`). The other printers have only been simulated. Of the AIs, only Claude has
been tested. Stay with the printer for your first print, and be ready to stop it.

Designs are only checked for size, loose pieces and mistakes in the code, not for strength or whether
they fit your real object. Check the sizes, and don't rely on a print for anything that could hurt someone
if it broke.

## Set up

You need Python 3.10 or newer, on a computer on the same network as the printer.

1. Run `python3 install.py` in this folder. It installs the Python packages, and on a Mac with Homebrew
   it also installs OrcaSlicer and OpenSCAD. Otherwise it links you to the downloads. Open OrcaSlicer
   once and add your printer.
2. Have an AI installed and signed in: [Claude Code](https://claude.com/claude-code), Codex or Gemini
   CLI. See "Choosing the AI" for others, including free ones that run on your computer.
3. On the printer, turn on **LAN Only mode** and **Developer Mode**. This disconnects it from Bambu's
   cloud, so expect Bambu Handy to stop working with it until you turn LAN Only mode off.
4. Run `./vibe --setup` and enter your printer's details. You can skip the ones you don't have yet and
   still design things.

On Windows, use `.venv\Scripts\python vibe_printing.py` wherever this says `./vibe`.

## Use

```
./vibe "a small plant pot with a drip tray"    # describe it
./vibe designs/small_plant_pot_drip.scad       # carry on with an earlier design
./vibe model.stl                               # print a model you already have
./vibe "a dice tower" --dry-run                # design, preview and slice, but don't print
```

After each preview, say what to change, press Enter if you like it, or type `undo`. Give real sizes when
something has to fit: "for a 32 mm pipe" works better than "for my pipe".

This works best for useful things and simple figures: hooks, stands, boxes, brackets, pots, signs, toys.
It builds from geometric shapes, so it won't do a realistic person or a detailed sculpture.

Designs are saved in `designs/` as OpenSCAD files. The sizes are at the top, so you can edit them by hand.

| Option | What it does |
|---|---|
| `--dry-run` | Don't contact the printer |
| `--ai codex` | Use a different AI |
| `--height 80` | Scale to this height in mm |
| `--layer 0.12` | Finer layers, slower print (default 0.20, or 0.16 for busts) |
| `--no-supports` | Print without supports |
| `--upload-only` | Send the file, but don't start printing |
| `--up y`, `--turn 90`, `--cut 20` | Fix a model that's lying down, facing the wrong way, or needs 20% sliced off the bottom |

The preview shows the object without supports. Open the `.gcode.3mf` file in OrcaSlicer to see those.

### Choosing the AI

It uses the first of Claude, Codex and Gemini that is installed. To pick another, use `--ai`, or answer
the question in `--setup`. Any command works if it reads a question and prints an answer:

```
./vibe "a dice tower" --ai codex
./vibe "a dice tower" --ai "ollama run qwen3-coder"    # free, runs on your computer
```

Small models that run on your own computer make more mistakes. The tool sends mistakes back to the AI to
fix, up to three times.

## Busts of people

### From lots of photos (Mac only)

This uses Object Capture, which is built into macOS. It's free, and the photos stay on your Mac. It
measures the real head, so it should look more like the person than AI working from one photo.

1. Sit them on a stool in soft, even light, away from the walls. Ask them to keep still, with the same
   expression and their eyes on one spot. Tie back loose hair, and take off glasses.
2. Walk around them, taking a photo every few steps so that each overlaps the last by at least 70%.
   Do one lap at eye level, one looking slightly up and one looking slightly down: 40-80 in all.
3. Keep the whole head and shoulders in frame. Don't use flash, zoom or Portrait mode.
4. Put only those photos in a folder, then run `./vibe that-folder --dry-run`.

If the preview doesn't start on the face, click **Right**, **Back** and **Left** until you find it, then
add `--turn 90`, `180` or `270` to match. The tool prints the path of the scanned `.obj` file, so you can
change settings without scanning again:

```
./vibe sam_print/scan/<name>.obj --bust --up y --turn 90 --cut 20 --dry-run
```

It needs Apple's command line tools: `xcode-select --install`.

### From one photo

Run [Hunyuan3D-2](https://github.com/Tencent-Hunyuan/Hunyuan3D-2)'s `api_server.py` on a computer with
a strong NVIDIA card, and give its address during `--setup`. Check its licence first: it reportedly
doesn't cover the UK, EU or South Korea. Without a server, make the bust in
[MakerLab](https://makerworld.com) and run `./vibe bust.stl --bust`.

## Limits

- A1, A1 mini, P1S, P2S, X1, X1 Carbon and X1E, with a 0.4 mm nozzle.
- One colour of PLA, with Bambu's PLA Basic settings (PLA Matte for busts).

## Privacy and safety

- Your descriptions and designs go to the AI you use, unless it runs on your computer. The tool gives
  Claude no tools, and Codex a read-only sandbox. Designs that try to read files are rejected.
- Photo scans stay on your Mac. Single photos go only to the Hunyuan3D server you choose. The preview
  works offline.
- `.gitignore` keeps photos, models and prints out of this repo.
- The printer's access code is stored unencrypted in `.vibe_printing.json` in your home folder
  (`.bust2bambu.json` if you set it up before the rename).
- Bambu printers use self-signed certificates, so the tool can't verify the printer's identity. Use it
  only on a network you trust.
- Ask before you print someone's face.

## Tests

```
.venv/bin/pip install pytest
.venv/bin/python -m pytest
```

## Licence

[MIT](LICENSE). The ground plan in `designs/castle_leslie.scad` is based on data © OpenStreetMap
contributors, under the [ODbL](https://www.openstreetmap.org/copyright).
