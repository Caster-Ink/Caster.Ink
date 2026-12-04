---
title: Install on Linux (not ready)
description: The Caster.Ink Linux AppImage. It isn't ready yet; this page says what exists and what has been tested.
sidebar:
  order: 4
  label: Install on Linux
  badge:
    text: Not ready
    variant: caution
---

:::danger[Not ready]
The Linux version isn't ready and isn't published. It has been tested in Docker containers only, not on a real
Linux desktop, and no cast has run on Linux yet. Use it only if you want to help test it.
:::

## What exists

An AppImage: one file, about 3.2 GB, with everything except the models: Python, the Python packages (the same
versions as the Windows setup program), the two compiled Hunyuan3D modules (for RTX 20 to 40 cards), and Caster.Ink
itself. Building it is described in the
[README on GitHub](https://github.com/Caster-Ink/Caster.Ink#linux-appimage-not-ready-yet).

## Running it

```sh
chmod +x Caster.Ink-0.1.0-x86_64.AppImage
./Caster.Ink-0.1.0-x86_64.AppImage
```

The first time, it opens on the same [setup screen](/docs/getting-started/first-start/) as on Windows: the
licences, then the model download (about 20 GB).

It doesn't add itself to the app menu.

### If it doesn't start

Starting an AppImage needs FUSE. Which FUSE package your Linux needs for this AppImage hasn't been tested. Without
FUSE, unpack it (about 7 GB) and start it from the unpacked folder:

```sh
./Caster.Ink-0.1.0-x86_64.AppImage --appimage-extract
squashfs-root/AppRun
```

## What goes where

| Folder | What's in it |
|---|---|
| `~/Caster.Ink/models` | The models |
| `~/Caster.Ink/library` | Your casts |
| `~/Caster.Ink/logs` | The log |
| `~/.config/Caster.Ink` | Your settings (`$XDG_CONFIG_HOME/Caster.Ink` when that variable is set) |

Linux has one setting Windows doesn't: [Window](/docs/settings/#window-linux-only), for desktops where moving or
resizing Caster.Ink's window doesn't work well.

## What has been tested

Tested in Docker containers (2026-11-17): in a plain Ubuntu 22.04 it starts, opens its window without a screen,
and the setup screen's download starts, pauses and resumes. With the RTX 2060 passed into the container, PyTorch
sees the GPU and the compiled module works.

Not tested: a real Linux desktop, a real model download, a cast.
