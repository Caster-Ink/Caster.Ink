---
title: What you need
description: Graphics card, memory, disk space and system for Caster.Ink, and what has been tested.
sidebar:
  order: 2
---

Caster.Ink has been built and tested on one computer: Windows 11, an RTX 2060 laptop GPU with 6 GB of video
memory, and 32 GB of RAM. Anything else on this page that isn't that computer is untested.

## Graphics card

- **An NVIDIA graphics card with 6 GB of video memory or more.** A cast peaks at about 5.8 GB of video memory on
  the RTX 2060. Other graphics cards haven't been tested.
- **The Windows setup program** carries a texture module compiled for RTX 20xx and GTX 16xx cards only. On other
  cards the texture step is likely to fail. This hasn't been tested. Installing
  [from source](/docs/getting-started/install-from-source/) compiles that module for your own card.
- AMD and Intel graphics cards aren't supported: the models need CUDA.

## Memory (RAM)

Measured on the development computer with one image: the 3D models used about 18–22 GB, and removing the
background used about 8.6 GB more when both ran at the same time. This is one measurement, not a tested minimum.

If a cast runs out of memory, **safe mode** keeps the two apart: the cutout is made while the 3D models are out of
memory. See [Settings: Memory](/docs/settings/#memory).

**Extra views** needs about 18 GB of free RAM while ComfyUI makes the views.

## Disk space

| What | Size |
|---|---|
| The models (downloaded on the first start) | about 20 GB |
| Hunyuan3D-2mv, only for Extra views (optional) | 4.6 GB more |
| The Python packages | about 5 GB once installed (about 3.2 GB to download) |
| Your library | each cast keeps its concept images and model files: about 30–90 MB per cast on the development computer |

## System

- **Windows 10 or 11, 64-bit.** The setup program accepts Windows 10 and later; only Windows 11 has been tested.
- **Linux** is being worked on and is [not ready yet](/docs/getting-started/install-linux/).
- **macOS** isn't supported (no NVIDIA GPU).
- **An internet connection** for the first start, to download the models. After that, Caster.Ink works offline.

## For Extra views and Solid windows only

ComfyUI with the ComfyUI-GGUF custom node and the Qwen-Image-Edit 2511 files. See
[Extra views and Solid windows](/docs/using/extra-views/#what-you-need).
