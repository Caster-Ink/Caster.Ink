---
title: What Caster.Ink is
description: What Caster.Ink does, step by step, and which models it uses.
sidebar:
  order: 1
---

Caster.Ink is a desktop app that turns a short text description, or an image, into a textured 3D model. It runs
entirely on your own computer: no account, no cloud, no upload. It's free and open source (GPL-3.0-or-later).

## How a model gets made

1. **Concepts.** You describe an object and pick a style. SDXL-Lightning draws four concept images. A crop check
   marks each one: ✓ when the whole object is in the frame, ⚠ when it's likely cut off.
2. **Cast.** You pick a concept, or drop in your own image. Caster.Ink removes the background (BiRefNet-lite),
   Hunyuan3D-2mini builds the shape, loose pieces are cleaned up, and Hunyuan3D-2.0 paints the texture.
3. **Library.** Every cast is kept with its prompt, seed and settings. You can export it as GLB, OBJ or STL, check
   it for 3D printing, or send the shape to Blender and bring it back to be painted again.

On the development computer (RTX 2060, 6 GB) each concept takes about 9 seconds once the concept model is loaded,
and a cast takes about 4 minutes.

## Optional steps

- **Review stops** let you brush the cutout by hand before the shape is built, and choose which pieces to keep
  before the texture is painted. See [Review stops](/docs/using/review-stops/).
- **Extra views** makes back and side views of the object first, so the back of the model isn't guessed from the
  front alone. It needs ComfyUI and adds about half an hour per object. See
  [Extra views and Solid windows](/docs/using/extra-views/).
- **The batch queue** takes a list of prompts and works through them. See [The batch queue](/docs/using/batch/).

## The models it uses

Caster.Ink downloads these the first time you start it. They aren't part of Caster.Ink and keep their own
licences ([Licences](/docs/help/licences/)).

| Model | What it does |
|---|---|
| SDXL base 1.0, SDXL-Lightning, SDXL VAE (fp16 fix) | Draw the concept images |
| u2net | The crop check on concepts |
| BiRefNet-lite | Removes the background before a cast |
| Hunyuan3D-2mini | Builds the shape |
| Hunyuan3D-2.0 paint | Paints the texture |
| Hunyuan3D-2mv (optional) | Builds the shape from several views, for Extra views |
| Qwen-Image-Edit 2511 (optional, through ComfyUI) | Makes the extra views and solid windows |

:::caution[Where the Hunyuan3D licence applies]
The Tencent Hunyuan 3D 2.0 Community License, which covers the shape and texture models, does not apply in the
European Union, the United Kingdom or South Korea. Use there isn't licensed. Read
[Licences](/docs/help/licences/) before you use or share anything made with it.
:::
