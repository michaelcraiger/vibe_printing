# bust2bambu

Turn a photo or 3D model of someone's head into a print on your Bambu Lab printer.

It stands the bust up, scales it, gives it a flat base, **shows it to you in 3D**, slices it with
OrcaSlicer, and sends it to the printer over your own network. Nothing is sent until you say yes.

![The 3D preview, showing a sample head on the build plate](docs/preview.png)

## Before you rely on it

This has been tested with real OrcaSlicer and a simulated printer, **not yet with a real one**. Stay
with the printer for your first print, and be ready to stop it.

## Set up

You need Python 3.10 or newer, on a computer on the same network as the printer.

1. Run `python install.py` in this folder (`python3` on a Mac). It installs the Python packages, and
   OrcaSlicer too on a Mac with Homebrew or Windows with winget. Otherwise it links you to the
   download. On Linux, open OrcaSlicer once, add your printer, and set `ORCA_SLICER` to its path.
2. On the printer, turn on **LAN Only mode** and **Developer Mode**. This disconnects it from Bambu's
   cloud, so expect Bambu Handy to stop working with it until you turn LAN Only mode off.
3. Turn on the packages, then enter your printer's details:

   ```
   source .venv/bin/activate          # Mac and Linux
   .venv\Scripts\activate             # Windows
   python bust2bambu.py --setup
   ```

## Use

```
python bust2bambu.py bust.stl              # a model, e.g. exported from MakerLab
python bust2bambu.py face.jpg              # a photo; needs a Hunyuan3D server, see below
python bust2bambu.py bust.stl --dry-run    # preview and slice only
```

| Option | What it does |
|---|---|
| `--height 120` | Height in mm |
| `--layer 0.12` | Finer layers, slower print (default 0.16) |
| `--up y` | Use if the bust is lying down in the preview |
| `--no-supports` | Print without supports |
| `--upload-only` | Send the file, but don't start printing |

Files go in a `<name>_print` folder next to your photo or model. The preview shows the bust itself,
without supports; open the `.gcode.3mf` in OrcaSlicer to see those.

### Starting from a photo

Run [Hunyuan3D-2](https://github.com/Tencent-Hunyuan/Hunyuan3D-2)'s `api_server.py` on a computer with
a strong NVIDIA card, and give its address during `--setup`. Check its licence first: it reportedly
doesn't cover the UK, EU or South Korea. Without a server, make the bust in
[MakerLab](https://makerworld.com) and use the exported STL.

## Limits

- A1, A1 mini, P1S, P2S, X1, X1 Carbon and X1E, with a 0.4 mm nozzle.
- One colour of PLA, using Bambu's PLA Matte settings.

## Privacy and safety

- Photos go only to the Hunyuan3D server you choose. The preview works offline.
- `.gitignore` keeps photos, models and prints out of this repo.
- The printer's access code is stored unencrypted in `.bust2bambu.json` in your home folder.
- Bambu printers use self-signed certificates, so the tool can't verify the printer's identity. Use it
  only on a network you trust.
- Ask before you print someone's face.

## Tests

```
pip install pytest
pytest
```
