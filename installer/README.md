# The Windows setup program

`build.ps1` makes `dist\CasterInk-Setup-<version>.exe` (Inno Setup). Everything it collects and builds is under
`dist\`, which git ignores.

## What an installed copy looks like

```
<install folder>\            default %LOCALAPPDATA%\Programs\Caster.Ink; no administrator rights
  python\                    a private Python 3.10 (standard library only)
  uv\uv.exe
  env\                       the Python packages, made by setup with uv (install_packages.py)
  uv-cache\                  uv's download cache
  versions\0.1.0\            caster\, vendor\Hunyuan3D-2GP\, branding\, licences, VERSION, requirements.lock, wheels\
  current.txt                the version the launcher starts
  launch.pyw                 the launcher: sets CASTER_HOME, starts env\Scripts\pythonw.exe -m caster
  install_packages.py
  library\  models\  logs\  runtime\     made by Caster.Ink; setup and uninstall never touch them
```

Machine settings stay in `%APPDATA%\Caster.Ink\settings.json`. The models are not in the setup program:
Caster.Ink's first-run screen downloads them (`caster\setup_page.py`, `caster\downloads.py`).

## Building it

Needed on the build computer:

- **Inno Setup 6.** `winget install --id JRSoftware.InnoSetup --source winget --scope user`
- **uv**, and the standalone Python 3.10 it manages: `uv python install 3.10`
- **Microsoft's Visual C++ runtime installer**, saved as `dist\downloads\vc_redist.x64.exe`, from
  `https://aka.ms/vs/17/release/vc_redist.x64.exe`. `build.ps1` refuses a file that isn't signed by Microsoft.
- **A working environment** (the developer install in the main README) whose `site-packages` has the two
  compiled Hunyuan3D modules.
- **The Hunyuan3D-2GP submodule**, checked out.

```powershell
powershell -File installer\build.ps1
```

In a git worktree without its own `.venv` and submodule, point it at the ones that exist:

```powershell
powershell -File installer\build.ps1 -Vendor <checkout>\vendor\Hunyuan3D-2GP -SitePackages <checkout>\.venv\Lib\site-packages
```

Only files that git tracks are copied from `caster\` and from the submodule, so commit first: the build prints a
note when the working tree has uncommitted changes, and `VERSION` then says `commit=<id>+changes`.

## The files here

| File | What it is |
|---|---|
| `build.ps1` | Collects `dist\stage` and runs Inno Setup. |
| `caster.iss` | The Inno Setup script: folder choice, files, VC++ runtime when missing, packages, shortcuts, uninstall. |
| `launch.pyw` | The launcher the shortcut runs. |
| `install_packages.py` | Makes `env\` and installs the packages with uv. Setup runs it; running setup again continues it. |
| `requirements.lock` | Every package of the tested environment at its exact version, with hashes. |
| `make_module_wheels.py` | Packs the two compiled Hunyuan3D modules from a working environment into wheels. |
| `make_models_manifest.py` | Writes `caster\models_manifest.json` from a working models folder. |

## Remaking `requirements.lock`

It is the working environment's package list, minus the two Hunyuan3D modules (they come as wheels), with hashes
added. Run from the project folder, with the environment that passed the tests:

```powershell
uv pip freeze --python .venv\Scripts\python.exe | Where-Object { $_ -match '^[A-Za-z0-9_.\-]+==' -and $_ -notmatch '^(custom[-_]rasterizer|mesh[-_]processor)==' } | Set-Content frozen.txt -Encoding utf8
uv pip compile frozen.txt --no-deps --generate-hashes --no-header --no-annotate --python-version 3.10 --python-platform x86_64-pc-windows-msvc --extra-index-url https://download.pytorch.org/whl/cu124 --index-strategy unsafe-best-match --emit-index-url -o installer\requirements.lock
```

Add `--system-certs` to the second command on a network that inspects HTTPS. `--no-deps` keeps the list exactly as
tested: setup installs it with `--no-deps` too, so nothing is added on the person's computer.

## The two compiled Hunyuan3D modules

The setup program carries the modules as they were compiled on the development computer on 2026-11-07, packed by
`make_module_wheels.py` without recompiling. They need the Visual C++ runtime (`MSVCP140.dll`,
`VCRUNTIME140.dll`, `VCRUNTIME140_1.dll`), which is why setup installs it when it is missing;
`custom_rasterizer_kernel` also needs `cudart64_12.dll`, which comes inside the torch package.

To compile them again (not re-run since 2026-11-07; these are the commands from the main README, which follow the
Hunyuan3D-2GP README): install Visual Studio 2022 Build Tools (C++) and the CUDA Toolkit 12.4, open **Developer
PowerShell for VS 2022**, go to the project folder and run:

```powershell
$py = "$PWD\.venv\Scripts\python.exe"
Push-Location vendor\Hunyuan3D-2GP\hy3dgen\texgen\custom_rasterizer; & $py setup.py install; Pop-Location
Push-Location vendor\Hunyuan3D-2GP\hy3dgen\texgen\differentiable_renderer; & $py setup.py install; Pop-Location
```

The Windows `custom_rasterizer_kernel` packed today holds code for one GPU type only, `sm_75` (RTX 20xx / GTX
16xx): it was compiled with the laptop's RTX 2060 visible and no `TORCH_CUDA_ARCH_LIST` (read from the module's
CUDA section on 2026-11-17). Other cards are likely to fail at the texture step; not tested.

### On Linux (for the AppImage)

Compiled and imported on 2026-11-17 in a container from `nvidia/cuda:12.4.1-devel-ubuntu22.04` (no GPU needed),
with Python 3.10.21 from uv and the Windows lock's versions of torch (2.5.1+cu124), pybind11, setuptools, ninja
and numpy. Copy the two folders out of the submodule first (`setup.py` writes `build/` next to the sources):

```sh
export TORCH_CUDA_ARCH_LIST="7.5;8.0;8.6;8.9"   # RTX 20 to 40; required: with no GPU visible torch 2.5 crashes
export MAX_JOBS=2
cd custom_rasterizer && python setup.py bdist_wheel -d ../wheels && cd ..
cd differentiable_renderer && python setup.py bdist_wheel -d ../wheels && cd ..
```

Results: `custom_rasterizer-0.1-cp310-cp310-linux_x86_64.whl` (4.7 MB) and
`mesh_processor-0.0.0-cp310-cp310-linux_x86_64.whl` (1.2 MB), about 5 minutes in all, both import after `torch`.
`custom_rasterizer` also needs Pillow, pygltflib, scipy and OpenCV to import. `custom_rasterizer_kernel` links
`libcudart.so.12`; in the build container that resolved to the CUDA toolkit's copy, so whether it finds torch's own
copy on a computer without the toolkit is still to be tested.

## Not done yet

- The setup program is not signed, so Windows SmartScreen warns about it.
- No updater: a newer setup program installs over the old one.
- It has not been run on a computer without Visual Studio, the CUDA Toolkit and Python.
