---
title: Reference
description: Start options, where Caster.Ink keeps its files, and keyboard shortcuts.
sidebar:
  order: 4
---

## Start options

For a copy run from source, in the project folder:

| Command | What it does |
|---|---|
| `python -m caster` | The desktop window (normal use). |
| `python -m caster --fake` | The full app with pretend engines: no GPU, no models, no setup screen. For trying the interface. |
| `python -m caster --fake --fake-setup` | The same, showing the setup screen with a pretend download. |
| `python -m caster --browser` | Serves the app and opens it in your default browser instead of its own window. |
| `python -m caster --headless` | Serves the app without opening anything, and prints its address. |
| `python -m caster --library DIR` | Uses another library folder for this run only. |
| `python -m caster --port N` | Serves on port N (default: any free port). |

Use `.venv\Scripts\python.exe` for `python`, or `pythonw.exe` to start without a console window.

The app is served on `127.0.0.1` only, so other computers on your network can't reach it.

## Where files live

### Windows, installed with the setup program

| What | Where |
|---|---|
| The program | the install folder, default `%LOCALAPPDATA%\Programs\Caster.Ink` |
| Library | `library\` in the install folder, or the folder chosen in Settings |
| Models | `models\` in the install folder, or the folder chosen in Settings |
| Log and failure reports | `logs\caster.log`, `logs\reports\` in the install folder |
| Settings | `%APPDATA%\Caster.Ink\settings.json` |

### Windows, from source

The same, with the project folder instead of the install folder.

### Linux (AppImage, not ready)

| What | Where |
|---|---|
| Library, models, log | `~/Caster.Ink/library`, `~/Caster.Ink/models`, `~/Caster.Ink/logs` |
| Settings | `~/.config/Caster.Ink/settings.json` (or `$XDG_CONFIG_HOME/Caster.Ink/`) |

### Inside the library folder

| What | Where |
|---|---|
| One folder per cast | named after its date and prompt; see [The Library](/docs/using/library/#whats-in-a-casts-folder) |
| The queue | `queue.json` |
| Your remembered switches and style | `settings.json` |

## Keyboard and mouse

| Where | Key | What it does |
|---|---|---|
| Description box | Ctrl + Enter | Draw 4 concepts |
| Review cutout | Scroll | Zoom |
| Review cutout | Space + drag, or right-button drag | Move around |
| Settings and setup folder boxes | Enter / Escape | Save / undo the typing |
| Desktop window | Double-click the top bar | Maximise or restore |
| 3D viewers | Drag / scroll | Turn / zoom |

## Timings on the development computer

RTX 2060 laptop GPU (6 GB), 32 GB of RAM, Windows 11. Your times will differ.

| Step | Time |
|---|---|
| One concept, model loaded | about 9 s |
| A cast | about 4 min |
| Extra views (back and both sides) | about 28 min per object |
| Back and one side only | about 22 min |
| Solid windows | about 5.4 min per side |
| Painting an imported shape | about 3 min |
| Safe mode | about 40–104 s more per cast |
