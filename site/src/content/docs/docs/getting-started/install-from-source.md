---
title: Install from source
description: Run Caster.Ink from its source code on Windows.
sidebar:
  order: 5
---

Installing from source is for working on Caster.Ink; to use it, the [Windows setup program](/docs/getting-started/install-windows/)
is simpler. The [README on GitHub](https://github.com/Caster-Ink/Caster.Ink#from-source) has the exact commands;
this page gives the outline.

## You need

- Everything in [What you need](/docs/getting-started/requirements/).
- **Python 3.10** exactly, and [uv](https://docs.astral.sh/uv/).
- **Visual Studio 2022 Build Tools (C++)** and the **CUDA Toolkit 12.4**, to compile two small Hunyuan3D modules.
- **git**.

## Outline

1. **Get the code** with `git clone --recursive`, so the Hunyuan3D-2GP submodule comes too.
2. **Create the environment** with uv and install the packages (PyTorch for CUDA 12.4 among them).
3. **Compile the two Hunyuan3D modules** in *Developer PowerShell for VS 2022*. Compiling them yourself builds
   them for your own graphics card.
4. **Start Caster.Ink**:

   ```powershell
   .venv\Scripts\python.exe -m caster
   ```

   It opens on the [setup screen](/docs/getting-started/first-start/), which downloads the models into `models\` in
   the project folder (or the folder chosen in Settings).

Use `pythonw.exe` instead of `python.exe` to start it without a console window; the log then goes to
`logs\caster.log`.

## Trying the interface without a GPU

```powershell
.venv\Scripts\python.exe -m caster --fake
```

`--fake` runs the whole app with pretend engines: no GPU, no models, no setup screen. The concept images and
models it shows are placeholders. Other start options are listed in [Reference](/docs/help/reference/).
