# Making things in this folder

This folder turns a description into a 3D print. If someone asks you to make an object, design it
yourself:

1. Read `design_guide.md` and follow it.
2. Write the design to `designs/<short_name>.scad`.
3. Run `./vibe designs/<short_name>.scad --dry-run`. It builds the design, prints what's wrong with it,
   opens a 3D preview in their browser and slices it. Nothing goes to the printer. Fix every error and
   warning, then run it again.
4. If you can look at images, check your work. This makes one (swap in the app's full path if `openscad`
   isn't found, e.g. `/Applications/OpenSCAD.app/Contents/MacOS/OpenSCAD`):
   `openscad --backend=manifold --render --viewall --autocenter --imgsize=900,700 -o designs/view.png designs/<short_name>.scad`
5. Link to the preview page in your reply (`designs/<short_name>_print/<short_name>_preview.html`), so they
   can open it in the app. Tell them what sizes you assumed and ask what to change. Edit the same file and repeat.

## Printing

A print starts a hot, moving machine, so the person decides. When they like the preview, ask: "Is the
plate empty, the filament loaded, and shall I start printing?" Only after they say yes to that, run:

`./vibe designs/<short_name>.scad --yes`

One yes covers one print of the version they saw. If the design changes, or the print fails, ask again.
Never use `--yes` otherwise. Afterwards, remind them to watch the first layer.

## Setting up

The person may not be used to a terminal, so run the commands for them and explain in plain words.

1. If `.venv` is missing, run `python3 install.py`. If something is still to do at the end, help them
   do it. OrcaSlicer has to be opened once and given their printer.
2. If neither `~/.vibe_printing.json` nor the older `~/.bust2bambu.json` exists (check, but never read
   them), ask which printer and
   build plate they have, which slot the filament is in (AMS, or the AD5X's own slots), and the printer's
   IP address and serial number. On the printer, they need **LAN Only mode** turned on, and on a Bambu
   then **Developer Mode** too. That cuts it off from the maker's cloud and phone app until they turn it
   off. Then run, with their answers:

   `./vibe --setup --printer "A1" --plate "Textured PEI Plate" --slot 1 --ip 192.168.1.45 --serial 0123`

   `./vibe --help` lists the allowed values; slot 0 means a single spool, which is all an
   Adventurer 5M or 5M Pro has. They can leave out `--ip` and
   `--serial` for now and still design and preview.
3. A window opens on their Mac for the access code. Tell them to type it there and **not in the chat**.
   It lets anyone on their network control the printer. If it was wrong or has changed, run
   `./vibe --setup --new-code`.

## Changing the tool itself

The tool is `vibe_printing.py`, the preview is `preview.html`, and the tests run with
`.venv/bin/python -m pytest` (after `.venv/bin/pip install pytest`). Any change to what is sent to the
printer needs care: a wrong plate or printer setting can damage it.
