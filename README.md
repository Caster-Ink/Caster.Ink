# Caster.Ink

Caster.Ink is a desktop app that turns a short text description, or an image, into a textured 3D model.
It runs entirely on your own computer: no account, no cloud, no upload.

1. **Concepts.** SDXL-Lightning draws four concept images from your prompt, in the style you pick
   (Freeform, Realistic, Hand-painted, Toon, Low poly, Voxel, Chibi, Sci-fi, Dark fantasy, Clay).
   A crop check flags takes where the object runs off the edge.
2. **Cast.** You pick a concept, or drop in your own image. The background is removed, Hunyuan3D-2mini builds
   the shape, loose pieces are cleaned up, and Hunyuan3D-2.0 paints the texture.
3. **Library.** Every cast is kept with its prompt, seed and settings. Export GLB, OBJ or STL (with a height in
   millimetres and a print check), or send the shape to Blender and bring it back for repainting.

Optional review stops let you brush the cutout by hand before the shape step and pick which pieces to keep
before texturing. **Extra views** (needs ComfyUI, see below) makes back and side views, so the back of a model
isn't invented from the front alone.

**The user guide is at [caster.ink/docs](https://caster.ink/docs/)** (its source is `site\src\content\docs\docs\`):
installing, the first start, every part of the app, Settings, troubleshooting and the licences. This README is for
building and running Caster.Ink from source and working on it.

## Status and requirements

This is a personal project, built and tested on one machine. Read this list before installing.

- **Windows only.** The app uses Windows APIs for its window, dialogs and process handling. Tested on Windows 11.
  A Linux version is being worked on and is not ready: there is a Linux AppImage (see Install), tested in Docker
  containers only, not on a real Linux desktop, and no cast has run on Linux yet.
- **NVIDIA GPU with 6 GB of video memory or more.** Developed on an RTX 2060 (6 GB, laptop). A cast takes about
  4 minutes there and peaks at about 5.8 GB of video memory. Other GPUs have not been tested.
- **Memory for a cast.** Measured on the development machine (32 GB of RAM, one image): the 3D models used about
  18-22 GB, and removing the background about 8.6 GB more when both ran at once. This is one measurement, not a
  tested minimum. Safe mode in Settings keeps the two apart.
- **Disk space:** about 20 GB for the models (the size the setup screen shows; 4.6 GB more for Hunyuan3D-2mv,
  which Extra views uses), about 5 GB for the Python packages, plus room for your library.
- **Extra views and Solid windows only:** ComfyUI with the ComfyUI-GGUF custom node and the Qwen-Image-Edit 2511
  files listed below, and about 18 GB of free RAM while they run.
- **Installing from source only:** **Python 3.10** exactly, [uv](https://docs.astral.sh/uv/), and **Visual Studio
  2022 Build Tools (C++)** with the **CUDA Toolkit 12.4** to build two small Hunyuan3D extensions. The setup
  program needs none of these.

## Install

There are two ways. The setup program is for using Caster.Ink; installing from source is for working on it.

### With the setup program (Windows)

Download it from [caster.ink/download](https://caster.ink/download/) (`CasterInk-Setup-<version>.exe`, about
51 MB). To build one yourself, follow `installer\README.md`; it needs a working install from source on the computer
that builds it.

1. **Run the setup program.** It installs for your user only, without administrator rights, into
   `%LOCALAPPDATA%\Programs\Caster.Ink` unless you choose another folder. It isn't signed yet, so Windows
   SmartScreen may warn about it. If the Microsoft Visual C++ runtime is missing, setup installs it, and Windows
   asks for permission for that one step.
2. **Setup downloads the Python packages** (about 3.2 GB, about 5 GB once installed) into the install folder. If
   that stops, for example without internet, run the setup program again: it continues.
3. **Start Caster.Ink from the Start menu.** The first time, it opens on a setup screen: read and accept the
   licences, check the models folder, and download the models (about 20 GB; tick Hunyuan3D-2mv for Extra views).
   You can pause, resume, or close Caster.Ink in the middle: the next start continues where it stopped. Every file
   is checked against the version Caster.Ink was tested with.

Your library, the models and the log go into the install folder, next to the program files (`library\`,
`models\`, `logs\`). Settings can point the library and the models somewhere else.

**Uninstall** from Windows Settings, Apps, Installed apps. It removes the program files and the Python packages.
It leaves `library\`, `models\` and `logs\` in the install folder and your settings in `%APPDATA%\Caster.Ink`,
and says so at the end. Delete those yourself if you don't want them any more.

Tested on the development machine (2026-11-16): a silent install, a concept run and a cast in the installed copy, a
real download of four models (1.05 GB) through the setup screen, and the uninstall. On 2026-12-03, version 0.1.0:
the setup program's pages and the setup screen clicked through by hand, and a complete install on a fresh computer
without the developer tools, including the Visual C++ runtime step and the full model download.

### Linux AppImage (not ready yet)

One file with everything except the models: Python, the Python packages (the same versions as the Windows setup
program), the two Hunyuan3D extensions compiled for RTX 20 to 40 cards, and the code. It isn't published yet.

**Build it** (on Windows, with Docker Desktop running; the first time it downloads about 7.5 GB, NVIDIA's CUDA build
image and the packages, and a build takes about 12 minutes):

```powershell
powershell -File packaging\linux\build.ps1 -Vendor vendor\Hunyuan3D-2GP
```

It also needs `packaging\linux\downloads\appimagetool-x86_64.AppImage` (appimagetool 1.9.1) and
`packaging\linux\downloads\runtime-x86_64` (type2-runtime 20251108) from github.com/AppImage; the build checks their
SHA-256. The result is `dist\Caster.Ink-<version>-x86_64.AppImage`, about 3.2 GB. `packaging\linux\make_linux_lock.py`
remakes the package list from `installer\requirements.lock`.

**Run it** on Linux:

```sh
chmod +x Caster.Ink-0.1.0-x86_64.AppImage
./Caster.Ink-0.1.0-x86_64.AppImage
```

The first time, it opens on the same setup screen as on Windows: the licences, then the model download (about
20 GB) into `~/Caster.Ink/models`. Your library and the log go into `~/Caster.Ink` too, settings into
`~/.config/Caster.Ink`. The options from the Run section work the same way, for example `--fake`.

Starting it this way needs FUSE on the computer; which FUSE package a given Linux needs for this AppImage's runtime
hasn't been tested. If it doesn't start, `./Caster.Ink-0.1.0-x86_64.AppImage --appimage-extract` unpacks it (about
7 GB) into `squashfs-root`, and `squashfs-root/AppRun` starts it from there (that is how the container tests run it).
It doesn't add itself to the app menu.

Tested in Docker containers only (2026-11-17, `packaging\linux\test\run.ps1` and `gpu.ps1`): in a plain Ubuntu 22.04
it starts, opens its window without a screen, and its setup screen's download starts, pauses and resumes; with the
RTX 2060 passed in, torch sees the GPU and the compiled extension works. Not tested: a real Linux desktop, a real
model download, a cast.

**Tester guide.** The checks for a tester on a real Linux desktop (T1-T6, W1-W10 and P1-P7, the same ids as the
roadmap items `linux-build` and `linux-appimage`) are written up as a fillable PDF: the checks in the order to run
them, a result choice and a notes box for each, and a short version of the docs. Its content is
`docs\linux_tester_guide.html`. To make `docs\linux-tester-guide.pdf` (git-ignored), on Windows:

```powershell
.venv\Scripts\python.exe docs\linux_tester_guide_pdf.py
```

Microsoft Edge prints the page, then PyMuPDF adds the form fields. PyMuPDF is not in `pyproject.toml`; install it
into the environment yourself (`uv pip install --python .venv\Scripts\python.exe pymupdf`). The form was tested in
Acrobat Reader only.

### From source

All commands run in PowerShell from the project folder.

**1. Get the code, including the Hunyuan3D-2GP submodule:**

```powershell
git clone --recursive https://github.com/Caster-Ink/Caster.Ink.git
cd Caster.Ink
```

If you cloned without `--recursive`, run `git submodule update --init` once.

**2. Create the environment and install the packages:**

```powershell
uv venv --python 3.10 .venv
uv pip install --python .venv\Scripts\python.exe -r pyproject.toml --extra dev --constraint spike\constraints.txt --extra-index-url https://download.pytorch.org/whl/cu124 --index-strategy unsafe-best-match
```

If your network inspects HTTPS traffic (some antivirus programs and company networks do), add `--system-certs`.

**3. Build the two Hunyuan3D extensions.** Open **Developer PowerShell for VS 2022** (it sets up the C++
compiler), go to the project folder, and run:

```powershell
$py = "$PWD\.venv\Scripts\python.exe"
Push-Location vendor\Hunyuan3D-2GP\hy3dgen\texgen\custom_rasterizer; & $py setup.py install; Pop-Location
Push-Location vendor\Hunyuan3D-2GP\hy3dgen\texgen\differentiable_renderer; & $py setup.py install; Pop-Location
```

These steps follow the Hunyuan3D-2GP README. The exact commands used on the development machine were not
written down at the time, so if a step fails, that README is the reference.

**4. Download the models.** Start Caster.Ink:

```powershell
.venv\Scripts\python.exe -m caster
```

When a model it needs is missing, it opens on the same setup screen as an installed copy: the licences, then the
download, into `models\` in the project folder or the folder chosen in Settings. The models are the exact
versions listed in `caster\models_manifest.json`. (The screen was tested in an installed copy; a checkout runs the
same code.)

Setting `CASTER_ONLINE=1` still lets the models download by themselves when they are first used, but the setup
screen covers the app as long as a model is missing, and that way fetches whole model folders, including files
Caster.Ink doesn't load.

## Run

```powershell
.venv\Scripts\python.exe -m caster
```

Use `pythonw.exe` instead of `python.exe` to start it without a console window. The log then goes to
`logs\caster.log`. An installed copy starts from its Start menu shortcut, and its log is `logs\caster.log` in the
install folder.

If a cast in safe mode still runs out of memory, Caster.Ink writes a report to `logs\reports\`. The error message
says where to send it.

Other ways to start it:

| Command | What it does |
|---|---|
| `python -m caster --fake` | The full app with fake engines: no GPU and no models needed. Good for trying the interface. |
| `python -m caster --browser` | Serves the app and opens it in your browser instead of its own window. |
| `python -m caster --headless` | Serves the app without opening anything, and prints its address. |
| `python -m caster --library DIR` | Uses another library folder for this run only. |

## Settings

The gear button at the top right opens Settings: the library and models folders, ComfyUI, memory (safe mode) and,
on Linux, the window. They are saved in `%APPDATA%\Caster.Ink\settings.json` (on Linux
`~/.config/Caster.Ink/settings.json`, or `$XDG_CONFIG_HOME/Caster.Ink/`), which Caster.Ink creates the first time it
starts; `CASTER_SETTINGS_DIR` points it at another folder (the tests use that). Every setting is described in the
docs: [Settings](https://caster.ink/docs/settings/).

## Extra views and Solid windows (optional)

These run Qwen-Image-Edit 2511 through a private, headless ComfyUI instance, and need ComfyUI with the ComfyUI-GGUF
custom node plus five model files. The list, and how to use the views, are in the docs:
[Extra views and Solid windows](https://caster.ink/docs/using/extra-views/). The file names are also in
`caster\views.py`.

## Tests

```powershell
.venv\Scripts\python.exe -m pytest
```

The tests use fake engines: no GPU or models needed. They never touch your real library or settings file. The
downloader and installer tests use a pretend network and install nothing.

The same tests on Linux, in a Docker container (Docker Desktop must be running; the first run builds an image
whose size on disk is given by `docker images caster-linux-tests`):

```powershell
powershell -File tests\linux\run.ps1
```

The checks of a built AppImage, in a plain Ubuntu 22.04 container (no GPU), and the short check with the GPU:

```powershell
powershell -File packaging\linux\test\run.ps1
powershell -File packaging\linux\test\gpu.ps1
```

The project folder is mounted read-only and the container is limited to 3 GB of memory. It leaves out the tests
that need torch or the model files.

## Roadmap

The plan is `docs\roadmap.yaml`: every item in phases (Now, Before launch, Launch, After launch, Parked, Done), with
an area, a status, and what it waits on. `tests\test_roadmap.py` checks the file's shape and its references, and is
part of the normal test run. To make `docs\roadmap.pdf` (git-ignored), on Windows:

```powershell
.venv\Scripts\python.exe docs\roadmap_pdf.py
```

It needs Microsoft Edge (it prints the page headless) and pyyaml (in the dev extras). The website's roadmap page
reads the same file.

## Website

`site\` holds the caster.ink website (Astro). Its home page has a demo that runs the app's real interface and
plays back a recorded session from `recordings\`.

```powershell
cd site
npm install
npm run dev
```

The user guide is part of the site (Starlight, at `/docs/`): its pages are in `site\src\content\docs\docs\`.

- `npm run shots` remakes the docs screenshots in `site\public\docs-img\` with Playwright (run
  `npx playwright install --only-shell chromium` once first). It plays the demo recordings and starts the app with
  fake engines and a throwaway settings and data folder, rewrites folder paths to neutral examples under
  `Users\you`, and refuses to save a screenshot that still shows the computer's user name or folders.
- `npm run check-links` checks a built site (`npm run build` first) for broken internal links and images.

## Known weak spots

The list, with what helps for each, is in the docs: [Known weak spots](https://caster.ink/docs/help/known-weak-spots/).
In short: the back and sides are guessed from one front image unless Extra views is used, Low poly isn't very low
poly, thin parts like whiskers can come out spiky, and Library thumbnails show the input image.

## Licence

Caster.Ink's own code is licensed under the **GNU General Public License v3.0 or later** (see `LICENSE`), with
an additional permission (see `LICENSE-EXCEPTION.md`) that allows combining it with Hunyuan3D and with the
SDXL base and SDXL-Lightning weights, whose licences have use restrictions the GPL doesn't otherwise allow.

Caster.Ink loads code and model weights that come under other licences, and you must follow those too:

- **Hunyuan3D-2GP** (the `vendor\Hunyuan3D-2GP` submodule) and the **Hunyuan3D-2, 2mini and 2mv** weights
  are covered by the Tencent Hunyuan 3D 2.0 Community License. Among other terms, it **does not apply in the
  European Union, the United Kingdom or South Korea**, and use outside its territory isn't licensed. Read the
  full terms in `vendor\Hunyuan3D-2GP\LICENSE` before you use or share anything made with it. The licence asks
  for this notice:

  > Tencent Hunyuan 3D 2.0 is licensed under the Tencent Hunyuan 3D 2.0 Community License Agreement, Copyright
  > © 2025 Tencent. All Rights Reserved. The trademark rights of "Tencent Hunyuan" are owned by Tencent or its
  > affiliate.

- **Concept models:**
  [stabilityai/stable-diffusion-xl-base-1.0](https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0) and
  [ByteDance/SDXL-Lightning](https://huggingface.co/ByteDance/SDXL-Lightning) are under the CreativeML Open
  RAIL++-M License, which lists uses that aren't allowed (its Attachment A) and requires anyone who shares the
  model to pass those restrictions on.
  [madebyollin/sdxl-vae-fp16-fix](https://huggingface.co/madebyollin/sdxl-vae-fp16-fix) is under the MIT License.
- **Extra views:** [Qwen-Image-Edit-2511](https://huggingface.co/Qwen/Qwen-Image-Edit-2511) (used as
  [unsloth's GGUF](https://huggingface.co/unsloth/Qwen-Image-Edit-2511-GGUF)), the
  [multiple-angles LoRA](https://huggingface.co/fal/Qwen-Image-Edit-2511-Multiple-Angles-LoRA), the
  [Lightning LoRA](https://huggingface.co/lightx2v/Qwen-Image-Edit-2511-Lightning) and the text encoder and VAE
  from [Comfy-Org/Qwen-Image_ComfyUI](https://huggingface.co/Comfy-Org/Qwen-Image_ComfyUI) are all under
  Apache-2.0.
- Licences can change: check each model's page for the current terms.
- **Python packages** keep their own licences (several are Apache-2.0, BSD or MIT; pymeshlab and mmgp are GPL-3.0).
- **model-viewer** (`caster\ui\vendor\`) is Google's web component for showing 3D models.
