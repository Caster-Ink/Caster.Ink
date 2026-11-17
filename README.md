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

## Status and requirements

This is a personal project, built and tested on one machine. Read this list before installing.

- **Windows only.** The app uses Windows APIs for its window, dialogs and process handling. Tested on Windows 11.
  A Linux version is being worked on and is not ready: the window (Qt), the process and memory handling and the
  settings have Linux versions, tested in a Docker container with fake engines and without a screen (see Tests),
  not on a real Linux desktop. Installing the models and building the Hunyuan3D extensions on Linux has not been
  tried, and there is no Linux package yet (an AppImage is planned).
- **NVIDIA GPU with 6 GB of video memory or more.** Developed on an RTX 2060 (6 GB, laptop). A cast takes about
  4 minutes there and peaks at about 5.8 GB of video memory. Other GPUs have not been tested.
- **Memory for a cast.** Measured on the development machine (32 GB of RAM, one image): the 3D models used about
  18-22 GB, and removing the background about 8.6 GB more when both ran at once. This is one measurement, not a
  tested minimum. Safe mode in Settings keeps the two apart.
- **Python 3.10** exactly, and [uv](https://docs.astral.sh/uv/) to install the packages.
- **About 37 GB of disk space** for the model weights, plus room for your library.
- **Visual Studio 2022 Build Tools (C++)** and the **CUDA Toolkit 12.4**, to build two small Hunyuan3D extensions.
- **Extra views and Solid windows only:** ComfyUI with the ComfyUI-GGUF custom node and the Qwen-Image-Edit 2511
  files listed below, and about 18 GB of free RAM while they run.

## Install

All commands run in PowerShell from the project folder.

**1. Get the code, including the Hunyuan3D-2GP submodule:**

```powershell
git clone --recursive https://github.com/eeveere/Caster.Ink.git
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

**4. Download the models.** Caster.Ink works offline. To let it download what's missing, start it once with
downloads allowed:

```powershell
$env:CASTER_ONLINE = "1"
.venv\Scripts\python.exe -m caster
```

The SDXL models download when you first draw concepts, Hunyuan3D-2mini and Hunyuan3D-2.0 when you first cast,
Hunyuan3D-2mv the first time you cast with Extra views, and the two background removers on first use (u2net,
168 MB, for the framing check on concepts; BiRefNet-lite, 214 MB, for cutouts). The background removers download
even without `CASTER_ONLINE`, because rembg fetches them itself. They go
into `models\` in the project folder, or the folder chosen in Settings. Close Caster.Ink when the downloads are
done, and start it normally from then on. (A complete download on a fresh machine has not been tested yet.)

## Run

```powershell
.venv\Scripts\python.exe -m caster
```

Use `pythonw.exe` instead of `python.exe` to start it without a console window. The log then goes to
`logs\caster.log`.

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

The gear button at the top right opens Settings. They are saved on this computer in
`%APPDATA%\Caster.Ink\settings.json`, which Caster.Ink creates the first time it starts. (The Linux code uses
`~/.config/Caster.Ink/settings.json`, or `$XDG_CONFIG_HOME/Caster.Ink/` when that variable is set.)

- **Library folder.** Where your casts are kept. By default it's `library\` in the project folder. Choosing
  another folder doesn't move or copy anything: Caster.Ink starts using that folder, and an empty one is fine.
  The change applies at once, but only while nothing is queued or running.
- **Models folder.** Where the model weights are. A change takes effect the next time you start Caster.Ink.
- **ComfyUI.** Its folder, its Python, its models folder and, for Comfy Desktop, its model-paths file. With
  everything left on "Default", Caster.Ink looks for a single Comfy Desktop install.
- **Memory.** *Always cast in safe mode* (off by default) makes each cast's cutout only while the 3D models are out
  of memory. When they are loaded, they are unloaded first and loaded again for the shape, which can take about
  40-104 s longer. *Retry in safe mode by itself* chooses which casts retry that way after running out of memory
  during the cutout: batches only (the default), or batches and single casts.
- **Window** (Linux only). *Use the desktop's title bar* replaces Caster.Ink's own top bar and window buttons with
  the desktop's, for a desktop where moving, resizing or snapping the window doesn't work well. It applies the
  next time you start Caster.Ink.

A library or models folder left on "Default" follows the project folder, so it still works if you move the
project. ComfyUI on "Default" is looked up again each time.

## Extra views and Solid windows (optional)

These two features run Qwen-Image-Edit 2511 through a private, headless ComfyUI instance. Caster.Ink doesn't
change your ComfyUI's own settings, input or output folders. You need:

- ComfyUI (Comfy Desktop, the portable build or a manual install) with the
  [ComfyUI-GGUF](https://github.com/city96/ComfyUI-GGUF) custom node.
- These files in ComfyUI's models folder:
  - `unet\qwen-image-edit-2511-Q4_K_M.gguf`
  - `text_encoders\qwen_2.5_vl_7b_fp8_scaled.safetensors`
  - `vae\qwen_image_vae.safetensors`
  - `loras\qwen-image-edit-2511-multiple-angles-lora.safetensors`
  - `loras\Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors`

The ComfyUI section in Settings says what's missing. On the development machine each view takes about
5.5 minutes, so Extra views adds about half an hour per object.

## Tests

```powershell
.venv\Scripts\python.exe -m pytest
```

The tests use fake engines: no GPU or models needed. They never touch your real library or settings file.

The same tests on Linux, in a Docker container (Docker Desktop must be running; the first run builds an image
whose size on disk is given by `docker images caster-linux-tests`):

```powershell
powershell -File tests\linux\run.ps1
```

The project folder is mounted read-only and the container is limited to 3 GB of memory. It leaves out the tests
that need torch or the model files.

## Website

`site\` holds the caster.ink website (Astro). Its home page has a demo that runs the app's real interface and
plays back a recorded session from `recordings\`.

```powershell
cd site
npm install
npm run dev
```

## Known weak spots

- The back and sides of a model are invented from a single front image, so they can be wrong. Extra views helps.
- The Low poly style doesn't come out very low poly.
- Thin parts such as whiskers can come out as spiky geometry.
- Library thumbnails show the input image, not a render of the model.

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
