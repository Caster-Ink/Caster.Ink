---
title: Install on Windows
description: Install Caster.Ink on Windows with the setup program.
sidebar:
  order: 3
---

:::caution[Not published yet]
The setup program isn't published yet: it comes with the first release. Until then, Caster.Ink installs
[from source](/docs/getting-started/install-from-source/). This page describes the setup program as it is built
today.
:::

Before you start, check [What you need](/docs/getting-started/requirements/). In particular: the setup program's
texture module is compiled for RTX 20xx and GTX 16xx cards, and other cards are likely to fail at the texture step
(not tested).

## Steps

1. **Run the setup program** (`CasterInk-Setup-<version>.exe`, about 51 MB). It installs for your user only and
   doesn't need administrator rights. The default folder is `%LOCALAPPDATA%\Programs\Caster.Ink`; you can choose
   another one. You can also tick *Create a desktop shortcut* (off by default).
   - The setup program isn't signed yet, so Windows SmartScreen may warn about it. See
     [Troubleshooting](/docs/help/troubleshooting/#windows-warns-about-the-setup-program).
   - If the Microsoft Visual C++ runtime is missing, setup installs it. Windows asks for permission for that one step.
2. **Setup downloads the Python packages**: about 3.2 GB, about 5 GB once installed, into the install folder. If
   this stops, for example because the internet connection drops, run the setup program again: it continues where
   it stopped.
3. **Start Caster.Ink** from the Start menu (or from the last page of the setup program). The first time, it opens
   on the setup screen, which downloads the models: see [First start](/docs/getting-started/first-start/).

## What goes where

| Folder | What's in it |
|---|---|
| The install folder | The program, its own Python and the Python packages |
| `library\` in the install folder | Your casts (Settings can choose another folder) |
| `models\` in the install folder | The models, about 20 GB (Settings can choose another folder) |
| `logs\` in the install folder | The log, `caster.log`, and failure reports |
| `%APPDATA%\Caster.Ink` | Your settings, `settings.json` |

## Updating

There's no updater yet. To install a newer version, run its setup program: it installs over the old one. Your
library, models and settings stay.

## Uninstalling

Uninstall from **Windows Settings → Apps → Installed apps**. This removes the program files and the Python
packages. It **leaves** `library\`, `models\` and `logs\` in the install folder, and your settings in
`%APPDATA%\Caster.Ink`, and says so at the end. Delete those yourself if you don't want them any more.

## What has been tested

Tested on the development computer (2026-11-16): an install without questions (silent), drawing concepts and a cast
in the installed copy, a real download of four models (1.05 GB) through the setup screen, and the uninstall.

Not tested yet: the setup program's own pages clicked through by hand, the Visual C++ runtime step, a computer
without the developer tools, and a full 20 GB model download.
