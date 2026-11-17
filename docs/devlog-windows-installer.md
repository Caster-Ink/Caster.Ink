# Dev log: the Windows installer

Work done on 2026-11-16 on branch `claude/windows-linux-installers-a7b4cd`. Written 2026-11-17.

## Where it stands

- Built: a setup program, `dist\CasterInk-Setup-0.1.0.exe` (50.9 MB, made with Inno Setup), and a first-run screen
  inside Caster.Ink that shows the model licences and downloads the models.
- Tested on the development laptop only: a silent install, a real cast in the installed copy, a 1.05 GB real model
  download, and an uninstall.
- Not tested: a computer without Visual Studio, the CUDA Toolkit and Python; the wizard pages; the Visual C++
  runtime step; Extra views in an installed copy.
- Commits: `659bbfc` (steps I1 and I2), `c7dbce4` (main merged in), `24f66ed` (step I3). Steps I4 and I5, and the
  download-address fix, are not committed yet. Step I6 (README and roadmap) is in progress.

## Why

Before this, installing Caster.Ink meant a git clone, uv, Visual Studio Build Tools, the CUDA Toolkit, compiling two
Hunyuan3D modules by hand, and a first start with `CASTER_ONLINE=1` so the models could download. The goal was one
setup program a person without developer tools can run.

The plan started from a summary that described the installer as an idea. Checking it against the code turned up
seven conflicts. The biggest ones:

- The Linux window was Windows-only at the time, so this work covers Windows only.
- The app keeps its library, models and logs next to its own code. With one folder per installed version, they would
  have landed inside a version folder.
- The summary's launcher checked GitHub on every start, while the app makes no network calls unless told to.

## Decisions

| # | Decision |
|---|---|
| D1 | Windows only. Linux gets its own plan (an AppImage). |
| D2 | One install folder holds the version folders, with `library\`, `models\` and `logs\` beside them. |
| D3 | No updater yet. The folder layout leaves room for one. |
| D4 | The scripted ComfyUI setup (for Extra views) is a separate plan. |
| D5 | The setup program installs the Python packages. The app's first-run screen downloads the models. |
| D6 | Inno Setup builds the setup program. |
| D7 | The downloader writes `refs\main` for each model, because the vendored Hunyuan code loads whatever revision that file names. |
| D8 | The two compiled Hunyuan3D modules are packed from the files compiled on 2026-11-07. Nothing is recompiled. |
| D9 | Setup carries Microsoft's Visual C++ runtime installer and runs it only when the runtime is missing. |
| D10 | Uninstall removes what setup installed and leaves the library, models, logs and settings. |

## The installed layout

```
<install folder>\            default %LOCALAPPDATA%\Programs\Caster.Ink, no administrator rights
  python\                    private Python 3.10
  uv\uv.exe
  env\                       the Python packages, installed by setup
  versions\0.1.0\            the app's code, the Hunyuan code, licences, VERSION
  current.txt                which version the launcher starts
  launch.pyw                 the launcher the Start menu shortcut runs
  library\  models\  logs\  runtime\     made by Caster.Ink; setup and uninstall leave them alone
```

Settings stay in `%APPDATA%\Caster.Ink\settings.json`.

## The steps

### I1. An installed copy finds its data

The launcher sets an environment variable, `CASTER_HOME`, to the install folder. When it is set, the default
library, models, logs and ComfyUI runtime folders live there. When it is not set (a git checkout), nothing changes.

An installed copy has no git, so failure reports read the commit from a `VERSION` file the build writes.

`pywebview` and `pythonnet` were missing from `pyproject.toml`. Main had already added them with pinned versions
when it was merged in, so this branch's own copy of that change was dropped before the merge to avoid a conflict.

### I2. Pinned models and a downloader

`caster\models_manifest.json` lists every model file the app loads: its Hugging Face repo, the exact revision, its
size and its SHA-256. A script made it by hashing a working models folder. Totals: 20.08 GiB needed, plus 4.59 GiB
for Hunyuan3D-2mv, which is optional.

The manifest leaves out files the code doesn't load: the 2mini `.ckpt`, the paint UNet `.safetensors`, the 2mv turbo
folder and `isnet-general-use`. That was judged from reading the code. The cast in I5 showed it holds for concepts
and single-image casts.

The downloader fetches what is missing, continues a stopped download from a `.part` file, checks size and SHA-256,
and only then gives the file its real name. It runs in its own process, so closing Caster.Ink stops it.

One change from the plan: the downloader uses Python's standard library instead of `huggingface_hub`, for exact
byte progress and one code path for the Hugging Face and GitHub files.

### I3. The first-run screen

When a required model is missing, the app opens on a setup screen instead of its main screen:

1. The licences: the Tencent Hunyuan 3D 2.0 Community License (with its territory limit), the CreativeML Open
   RAIL++-M License, and MIT and Apache-2.0 for the rest. One tick box, then Accept. The acceptance is stored in
   `settings.json` together with the text's version number, so changed wording asks again.
2. The download: model list with sizes, the models folder, free disk space, then Download, Pause and Resume.

The download refuses to start before the licences are accepted, or when the drive has too little free space.
`--fake --fake-setup` shows the screen with a pretend download, for working on the interface. The licence wording was
approved by the owner, and each link and licence name was checked on the live pages.

### I4. The setup program

`installer\build.ps1` collects the files and runs Inno Setup on `installer\caster.iss`. It copies only files git
tracks, which keeps compiler leftovers, logs and caches out without an exclude list.

- The Python packages: `requirements.lock` holds the exact 106 packages of the working environment, with hashes.
  Setup installs it with uv and adds nothing else.
- The two Hunyuan3D modules are packed into wheels from the working environment.
- Checking the modules with `dumpbin` showed both need the Visual C++ runtime (`MSVCP140.dll`), which neither Python
  nor torch ships. Setup carries Microsoft's runtime installer for that (25.6 MB, signature checked by the build).
- Setup shows the latest line of the package install while it runs, not a percentage.

The summary estimated about 40 MB. The result is 50.9 MB, mostly because of the Visual C++ runtime installer.

### I5. Testing on the development laptop

| Test | Result |
|---|---|
| Silent install | Exit code 0 after 207 s. The 108 installed packages were the same as the working environment's. |
| Start through the real launcher | The library, models and log were all under the install folder. |
| One concept run and one cast on the GPU | Concepts 136 s, cast 249.9 s, peak 5,401 MiB video memory; `model.glb` with 40,000 faces and a 2048 px texture. |
| Real download of 1.05 GB through the first-run screen | Every file identical to the original; `refs\main` right. |
| Pause and resume in the middle of a file | Worked on a 224 MB file: paused at 69 MB, resumed, file identical. |
| Uninstall | Removed the program files, shortcut and uninstall entry; left the library, models and logs. |

The models for the cast were hard links to an existing models folder (no download), with only the manifest's files.
The cast timings match the very first measurement from 2026-11-07 almost exactly (shape 38.4 s against 38.5 s,
texture 139.4 s against 138.2 s, the same peak), which is good evidence the installed copy runs the same binaries.

## The slow download servers

In I5 the two Hugging Face files downloaded at about 1.6 MB/s, while the GitHub files came at about 20 MB/s on the
same connection. At that speed the full 20 GB would take about 3.5 hours.

Ruled out, each by measurement: the downloader's read, write and hash code; the block size; the User-Agent; the
connection in general. The first few tests all looked fast, which was the confusing part.

The cause showed up once each test recorded the server address next to the speed. Hugging Face's download host had
13 addresses. From this network, two of them gave about 1.5 MB/s in two separate rounds; the other eleven gave 11 to
19 MB/s. A program keeps reaching the same address for a while (nine connections in a row landed on one slow
address), so a whole download was either fast or slow.

The fix: the downloader now picks the address itself. It measures each connection over 8 seconds, tries up to three
addresses, moves to one that is at least 1.5 times faster, and continues the file from where it stopped. It remembers
what it measured, so later files start on the best address. In a real test that started on a slow address on
purpose, the 394 MB file took 32 s instead of 262 s, and the second file took 20 s.

Not known: why those two addresses are slow, and whether they are slow from other networks too.

## Mistakes along the way

- The first pause-and-resume test paused at 0 bytes, so it tested nothing. A second test paused in the middle of a
  real file.
- One launcher test hung, because the command waited for the app the launcher had started. The app itself was fine.
- The first test install had an empty `redist\` folder. Fixed in the setup script.
- A test expectation for the address switch was wrong (the code correctly stays on an address that is nearly as
  fast). The test was fixed, not the code.

## Open findings

1. The crop check took 65 s on the first concept run of the fresh install. The app's own estimate is 6 s. Cause
   unknown.
2. One process peaked at 23.2 GB of memory during the cast, above the README's 18 to 22 GB.
3. The Settings page still has its own list of model folders and reports the optional Hunyuan3D-2mv as missing.
4. Right after pressing Download, the status reads "0 of 0" for a moment.
5. In a very deep install folder, 22 cache files with paths over 260 characters stayed after uninstall. Setup now
   deletes uv's cache when the package install finishes; that fix is built but not tested.

## Not done

- Signing. Unsigned, Windows SmartScreen warns about the setup program.
- An updater. A newer setup program installs over the old one.
- A test on a computer without developer tools.
- The scripted ComfyUI setup for Extra views.
