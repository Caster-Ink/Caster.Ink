---
title: Settings
description: The library and models folders, ComfyUI, memory and safe mode, the window on Linux, and the log.
---

The gear button at the top right opens **Settings**. They're saved on this computer, in
`%APPDATA%\Caster.Ink\settings.json` on Windows and `~/.config/Caster.Ink/settings.json` on Linux. The page shows the
file's path, with an **Open folder** button. Caster.Ink makes the file the first time it starts.

![The Settings page: the settings file's path, then the Library folder, Models folder and ComfyUI sections, each with its path box, a Default tag and Use default.](../../../assets/docs/settings.png)

## Folders: how the boxes work

Each folder has a box with its path and a tag: **Default**, **Chosen** (set by you), or **Not used**.

- Type a path and press **Save** (or Enter). Escape undoes the typing.
- **Change…** opens a folder picker (in the desktop window).
- **Use default** goes back to the default.

A folder on "Default" follows the install folder (or the project folder, when running from source), so it still
works if that folder moves.

## Library folder

Where your casts are kept. By default, `library\` in the install folder.

Choosing another folder **doesn't move or copy anything**: Caster.Ink starts using the other folder, and an empty
or new folder is fine. To take your casts along, move them yourself while Caster.Ink is closed. The change applies at
once, but only while nothing is queued or running. **Open in Explorer** opens the folder in use.

## Models folder

Where the models are. By default, `models\` in the install folder. The *Models folder* box on the
[setup screen](/docs/getting-started/first-start/) changes this same setting.

A change takes effect the next time you start Caster.Ink. Under the box, the page says *All model folders found.*
or lists the ones missing from the folder (Hunyuan3D-2mv among them, if you didn't download it).

## ComfyUI

*Optional.* Only [Extra views and Solid windows](/docs/using/extra-views/) use it.

| Box | What it is |
|---|---|
| ComfyUI folder | The folder with ComfyUI's `main.py` |
| ComfyUI's Python | The Python that runs that ComfyUI |
| ComfyUI's models folder | Where the Qwen files are |
| Extra model-paths file | Comfy Desktop makes one; **Don't use** turns it off |

With everything on **Default**, Caster.Ink looks for a single Comfy Desktop install, again each time. Changes apply
to the next Extra views or Solid windows job. Under the boxes, the page lists what's missing.

## Memory

A cast makes its cutout (the background removal) while the 3D models load. On a computer short of RAM, the two
together can run out of memory. **Safe mode** keeps them apart: the cutout is made only while the 3D models are out
of memory. When they're loaded, they're unloaded first and loaded again for the shape, which takes about 40–104
seconds longer.

- **Always cast in safe mode** (off by default): every cast uses safe mode.
- **After running out of memory during the cutout, retry in safe mode by itself for**:
  - **Batches only** (the default): a batch cast that runs out of memory retries in safe mode without asking, so a
    batch can run unattended. A single cast stops and offers **Retry in safe mode**.
  - **Batches and single casts**: both retry by themselves.

Changes apply to the next cast. A cast made in safe mode shows a *Safe mode* tag. More in
[Troubleshooting](/docs/help/troubleshooting/#a-cast-ran-out-of-memory).

## Window (Linux only)

Caster.Ink draws its own top bar and window buttons. If moving, resizing or snapping the window doesn't work well
on your desktop, turn on **Use the desktop's title bar** to use the desktop's own instead. It applies the next time
you start Caster.Ink. This section doesn't show on Windows.

## Log and version

**Open the log file** opens `caster.log`; its path is shown next to the button. The Caster.Ink version is shown
below it. Include the version when you report a problem.

## Also in the settings file

The settings file also records that the model licences were accepted on the setup screen, and which version of
that text it was. Your switches on the Create and Queue tabs, and the last style, are kept separately in the
library folder (`settings.json` there).
