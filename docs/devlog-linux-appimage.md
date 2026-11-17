# Dev log: Linux AppImage

2026-11-17, branch `claude/linux-process-memory-plan-fca213`. Commit `311d67e`, fast-forwarded into `main` the same
day (not pushed). The process layer and the window are in `docs/devlog-linux-build.md`.

## Status

- Built: `dist/Caster.Ink-0.1.0-x86_64.AppImage`, 3.17 GB (6.9 GB unpacked), in about 12 minutes, in Docker on the
  Windows development laptop.
- Tested in containers only: a plain Ubuntu 22.04 without a GPU, and one short check with the RTX 2060 passed in.
- Not tested: a real Linux desktop, a double-click start, a real model download, a cast.
- The merge into `main` also brought the Windows installer commits (I1-I6), because this branch had been
  fast-forwarded onto the installer branch before the work started.

## Starting point

- The Linux code (process layer, Qt window) ran from a source checkout only.
- The Windows installer work had just added `CASTER_HOME`, a `VERSION` file, the first-run screen with its model
  downloader, and `installer/requirements.lock` (the tested Windows package set). The AppImage builds on all four.
- An AppImage is mounted read-only while it runs, so nothing may be written next to the code.

## Decisions

| # | Decision |
|---|---|
| C1 | The other worktree is the Windows installer; whatever touches both is flagged |
| C2 | Everything inside except the models |
| C3 | Built in Docker on the Windows laptop |
| C4 | Built on Ubuntu 22.04 (nothing inside needs a newer system) |
| C5 | Data in `~/Caster.Ink` (`CASTER_HOME`); settings stay in `~/.config/Caster.Ink` |
| C7 | Updates by hand for now |
| C8 | Container tests without a GPU, plus one short GPU check |
| C9 | The shared `CASTER_HOME` / `VERSION` code: written by the Windows plan, reused here |
| C10 | A plain folder plus appimagetool |
| C11 | No app-menu integration |
| C12 | Roadmap and README updated |
| C13 | Same package versions as the Windows lock, with Linux hashes |
| C14 | Models through the app's first-run screen (replaced C6, `CASTER_ONLINE=1`) |
| C15 | Five fact updates after the installer work arrived |

Decided along the way:

- PNG icon: the `.ico`'s 256 px frame, saved as `branding/logo/caster.png`. (Qt on Linux reads the `.ico` itself,
  so the window icon needed no change; the AppImage format needs a PNG.)
- GPU types for the texture rasterizer: RTX 20 to 40 (`TORCH_CUDA_ARCH_LIST="7.5;8.0;8.6;8.9"`).
- `hf-xet` left out of the Linux lock: huggingface_hub asks for it on Linux x86_64 but never got it on Windows.
- Only `opencv-python-headless` on Linux (added after the first commit): the Windows lock also has `opencv-python`,
  and both write the same `cv2` folder, so which one ended up inside changed between builds. A rebuild then failed,
  because the window variant needs `libxcb`, which the build image lacks.
- The local-path test skips its user-name check for the Linux test container's own user (`castertest`); the
  local-path check still runs there.
- `build.ps1` retries Docker only on its "settings file in use by another process" start error.
- The font and OpenGL caches the system libraries write to `~/.cache` are accepted.

## Inside the AppImage

```
AppRun                 start script: sets CASTER_HOME (default ~/Caster.Ink), removes PYTHONHOME/PYTHONPATH,
                       starts Caster without changing the working folder; hidden --caster-python for tests
caster-ink.desktop     name and icon for the AppImage format (nothing is added to the app menu)
caster-ink.png, .DirIcon
python/                Python 3.10.21 (uv-managed, the Windows build's version) with 121 packages
app/                   caster/, vendor/Hunyuan3D-2GP/ (hy3dgen, LICENSE, NOTICE), branding, LICENSE, README, VERSION
```

Biggest parts unpacked: NVIDIA libraries 2.7 GB, torch 1.7 GB, PyQt6 539 MB.

## Files

- `packaging/linux/make_linux_lock.py` -> `requirements-linux.lock`: every pin of `installer/requirements.lock`
  except `pythonnet`, `clr-loader`, `msvc-runtime`, `pyreadline3` (Windows only) and `hf-xet`; plus the Qt set at
  the versions the window was tested with (PyQt6 6.12.1, PyQt6-Qt6 6.12.0, PyQt6-sip 13.13.1, PyQt6-WebEngine 6.140.1,
  PyQt6-WebEngine-Qt6 6.140.0, QtPy 2.4.3). uv adds what Linux needs on top: the `nvidia-*` libraries and triton.
  Platform `manylinux_2_35` (Ubuntu 22.04's glibc).
- `packaging/linux/Dockerfile`: `nvidia/cuda:12.4.1-devel-ubuntu22.04`, uv 0.12.5, Ubuntu's `file` program.
- `packaging/linux/build.sh`: checks the tools' SHA-256, copies Python in, installs the lock with `--no-deps
  --require-hashes`, compiles and installs both Hunyuan3D extensions, adds the app, precompiles all Python files,
  runs appimagetool 1.9.1 with type2-runtime 20251108.
- `packaging/linux/build.ps1`: memory and disk checks, copies the files git lists (plus new, not ignored ones) into
  `dist/linux-stage`, runs the build with everything read-only except `dist/`, 8 GB cap.
- `packaging/linux/test/`: `run.ps1` (libraries the computer must provide; the checks), `check_appimage.py`,
  `gpu.ps1` + `gpu_check.py`, a test image with a desktop's Qt and OpenGL libraries.
- Tests: `tests/test_apprun.py` (the real AppRun against a stand-in folder), `tests/test_linux_lock.py` (same versions
  as Windows, every Linux pin hashed).

## Steps and findings

0. **Checks first.** The Linux suite had never run the installer's tests: 3 failed because Python on Linux has no
   loader for `.pyw` (the test now names its loader). `tests/linux/run.ps1` ran 0 tests with zero or one argument
   (fixed).
1. **App changes.** None needed: nothing in Caster writes into the app folder. Python can't save `__pycache__` in a
   read-only folder, so the build precompiles.
2. **Extensions on Linux.** With no GPU visible, torch 2.5 crashes while picking GPU types (an empty list), so the
   types are given explicitly. Both compile in about 5 minutes and import after torch. Found on the way: the Windows
   `custom_rasterizer_kernel` holds code for `sm_75` only (RTX 20xx / GTX 16xx).
3. **The build.** The first full run stopped at the last stage because appimagetool needs `file`. Docker's settings
   file was locked by another process at the start of 2 of 4 runs. The final build: 11.8 minutes.
4. **Container checks** (plain Ubuntu 22.04, no Python, no CUDA toolkit, no GPU):
   - torch and both extensions import; CUDA's runtime library loads from inside the AppImage, not from a toolkit;
   - `--fake --headless` answers in 1.5 s;
   - first-run screen: 20.08 GiB missing; download refused before the licences are accepted; the download process
     starts, runs, and is gone after Pause, twice (model hosts pointed at an address that doesn't answer, so nothing
     was downloaded);
   - the window opens offscreen in both title-bar modes;
   - written in the home folder: `~/Caster.Ink`, `~/.config/Caster.Ink`, and the system's font and OpenGL caches;
   - a bare Ubuntu lacks 130 libraries the AppImage refers to; with a desktop's Qt and OpenGL set installed,
     everything above passed (most of the 130 belong to Qt and torchaudio parts Caster never loads).
5. **GPU check** (RTX 2060 passed into the container): torch sees it (compute capability 7.5); the compiled
   rasterizer draws a test triangle: 512 pixels on the GPU, the same 512 on the CPU, identical.
6. **Docs.** Roadmap item `linux-appimage`; README section "Linux AppImage (not ready yet)".

## Problems

- Size guesses: the CUDA build image is 11.4 GB on disk (guessed 8-10 GB); the AppImage is 3.17 GB (guessed
  3.5-4.5 GB).
- Unpacking the 11.4 GB image left Docker's Linux VM holding 14 GB of file cache, so Windows showed 4 GB free for a
  few minutes; it gave the memory back by itself.
- Several mistakes in the new check scripts while writing them (a file path that turned back into text in PowerShell, `$folder:` read as
  a drive name, the window driver looked up one folder too high, the container's own start command counted as a
  leftover Caster process). Each failed before or around the app, not in it.
- The first `requirements-linux.lock` (commit `311d67e`, pushed) contained the developer's Windows user name 108
  times: uv's "# via" comments named the temporary input file by its full path. The local-path test didn't scan
  `.lock` files. Fixed afterwards: the lock is made with `--no-annotate`, and the test now also scans `.lock`,
  `.ps1`, `.sh`, `.desktop`, `.iss`, `.pyw`, `Dockerfile` and `AppRun`. The name stays in the history of `311d67e`.
- Caster ends on SIGTERM by the signal itself, not by an orderly shutdown. No processes were left behind.

## Results

- Windows: 336 passed, 24 failed (`tests/test_tokens.py` only, needs the models folder; as before), 16 skipped.
- Docker Linux: 339 passed, 1 skipped, 1 deselected (after the fixes above).
- AppImage checks: all passed (`packaging/linux/test/run.ps1`, `gpu.ps1`).

## Not tested

Tester checks P1-P7 in `docs/roadmap.yaml`: start by double-click and from a terminal (FUSE); the window checks
W1-W10 from the AppImage; the first-run download of the real models; one cast and one Safe-mode cast with the memory
numbers; Extra views with her own ComfyUI; the earlier checks T1-T6.

## Open

- Licences of what the file redistributes (NVIDIA's CUDA libraries, PyQt6 and Qt, torch, the Hunyuan3D code).
- Hosting: 3.2 GB is over GitHub's 2 GB per release file (from memory, not checked).
- Which FUSE package a double-click start needs with this runtime (P1 shows it).
- Hunyuan3D-2mv can't be downloaded after the first run (same as on Windows).
- Recompile the Windows rasterizer for RTX 20 to 40 too?
