# Dev log: Linux build (process layer and window)

2026-11-16, branch `claude/linux-process-memory-plan-fca213`. Packaging (AppImage) not included.

## Status

- Done: Linux process and memory layer, Linux desktop window (Qt).
- Tested in a Docker Linux container only: no screen, no GPU, fake engines. Not yet run on a real Linux desktop.
- Windows code moved into its own files unchanged; Windows test results unchanged.
- Commits: `eb12ef4` (process layer, merged as `8742d9f`), `0dda543` (window, merged as `c913a79`).

## Starting point

Caster.Ink was Windows-only:

- Background removal and the private ComfyUI ran under a Windows Job Object (`ctypes.WinDLL`), which also enforced
  the 12 GB cutout memory cap and killed child processes when the app closed.
- The window used pywebview's Windows backend with a Win32 native frame for drag, snap and resize.
- Opening folders (`os.startfile`, `explorer /select`), the settings folder (`%APPDATA%`) and the out-of-memory
  message's numbers were Windows-only.

## Process and memory layer

| Area | Linux approach |
|---|---|
| Memory cap | Per-process `RLIMIT_DATA` via `resource.prlimit`, no systemd |
| Killing the process tree | Process group + watcher process |
| Free memory | `/proc/meminfo`, by overcommit mode |
| Remover killed without an error | Kernel `oom_kill` counter in `/proc/vmstat` |
| Peak memory | `VmData`, sampled every 0.25 s |
| Stored limit value | `"linux"` (Windows keeps `"windows"`) |
| Program list | RSS |
| Reveal a file | Open its folder |
| Settings folder | `$XDG_CONFIG_HOME/Caster.Ink`, else `~/.config/Caster.Ink` |
| ComfyUI location | Chosen in Settings, no guessing |
| GPU busy threshold | Unchanged until measured on a real machine |

Files:

- `caster/procs_windows.py`: Job Object code, moved unchanged from `engines/comfy.py`.
- `caster/procs_linux.py`: same interface for Linux. The limit is set right after the child starts, because
  `preexec_fn` is unsafe in threaded programs.
- `caster/_group_watch.py`: watcher holding a pipe to the app. When the app ends in any way, hard kill included, the
  pipe closes and the group is killed. The group leader's start time is checked first, so a reused process id is
  never killed.
- `caster/desktop.py`: open files, folders and links (`xdg-open` on Linux).
- `framing.py`, `service.py`, `machine.py`, `fake.py`, `api.py`, `settings_page.py`: system name and stored value
  instead of a literal "Windows". A remover killed by the kernel reports "probably Linux ran low on memory" when the
  `oom_kill` counter rose.

Verified first in a capped container: a child limited to 150 MB asking for 400 MB gets `MemoryError` and can still
write its error file; `/proc/vmstat` exposes `oom_kill`.

## Window

| Area | Choice |
|---|---|
| Distribution | Packaged (AppImage; Flatpak's sandbox conflicts with the process layer) |
| Toolkit | Qt via PyQt6 (GPL, compatible with Caster.Ink's GPL v3+) |
| Title bar | Caster's own top bar; Settings switch to the desktop's title bar, Linux only, next start |
| Layout | One file per system |
| Dependencies | pywebview 6.2.1; pythonnet (Windows); PyQt6, PyQt6-WebEngine, QtPy (Linux) |

Files:

- `caster/window_windows.py`: Windows window code, moved verbatim.
- `caster/window_linux.py`: pywebview Qt backend, frameless. Drag and resize via Qt's `startSystemMove` /
  `startSystemResize`; page calls passed to the Qt thread through a signal.
- `caster/app.py`: shared start code only.
- Settings: "Window" section with the title-bar checkbox, Linux only.

Verified first in the container (PyQt6 6.12.0, offscreen): window opens, page loads, page API present, system
move/resize available, maximize and restore events fire.

## Problems

- First container run: 11 failures from the container setup, not the app. Missing `libgssapi-krb5-2` for pymeshlab;
  user "root" matched the local-path test (`castertest` user added); one torch-dependent test deselected.
- Windows bug found: pywebview rejects the file-dialog filter `"Python (python.exe)"`, so choosing ComfyUI's Python
  in Settings likely failed on Windows. Changed to `"Python (*.exe)"`. Linux uses `"Python (*)"`.
- Safe-mode retry check written as `limit in ("windows", "linux")`, not "not the cap", so a missing value keeps
  Windows behaviour.
- Test image larger than estimated: 1.55 GB, 2.37 GB with Qt (estimate was 0.5-1 GB).
- Later (2026-11-17): `tests/linux/run.ps1` ran 0 tests with zero or one argument (PowerShell flattened the list to
  a string). Fixed, not yet committed.

## Results

- Windows: 288 passed, 24 failed (`tests/test_tokens.py` only, needs the models folder; same as before), 9 skipped.
- Docker Linux: 284 passed, 1 skipped, 1 deselected, including a real PyQt6 window in both title-bar modes.

## Not tested

- Real Windows window after the move: start, drag, snap, resize, maximize, close; no "Window" section in Settings;
  ComfyUI Python "Change…" opens a dialog.
- Real Linux desktop and GPU, tester checks in `docs/roadmap.yaml`:
  - T1-T6 (process layer): GPU busy threshold from `nvidia-smi`, a real cutout against the 12 GB cap, overcommit
    mode, hard kill with ComfyUI running, opening folders/logs/links, a real out-of-memory message.
  - W1-W10 (window), on a real desktop.

## Open

- GPU busy threshold on Linux (waits on T1).
- Whether a real cutout fits under 12 GB of `VmData` (`VmData` includes memory reserved but unused).
