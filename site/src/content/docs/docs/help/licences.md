---
title: Licences
description: Caster.Ink's licence, and the licences of the models it downloads.
sidebar:
  order: 3
---

## Caster.Ink

Caster.Ink's own code is free software under the **GNU General Public License v3.0 or later**
([`LICENSE`](https://github.com/Caster-Ink/Caster.Ink/blob/main/LICENSE)), with an additional permission
([`LICENSE-EXCEPTION.md`](https://github.com/Caster-Ink/Caster.Ink/blob/main/LICENSE-EXCEPTION.md)) that allows
combining it with Hunyuan3D and with the SDXL base and SDXL-Lightning weights, whose licences have use restrictions
the GPL doesn't otherwise allow.

## The models

The models aren't part of Caster.Ink. It downloads them from huggingface.co and github.com, and they keep their own
licences, which you must follow too. The [setup screen](/docs/getting-started/first-start/) shows them and asks you
to accept them before anything downloads. Licences can change: check each model's page for the current terms.

### Hunyuan3D (shape and texture)

**Hunyuan3D-2mini, Hunyuan3D-2.0 and Hunyuan3D-2mv**, and the Hunyuan3D-2GP code Caster.Ink runs them with, are
covered by the
[Tencent Hunyuan 3D 2.0 Community License](https://huggingface.co/tencent/Hunyuan3D-2/blob/main/LICENSE).

:::caution[Territory]
It **does not apply in the European Union, the United Kingdom or South Korea**, and use outside its territory
isn't licensed. Read the full terms before you use or share anything made with it.
:::

The licence asks for this notice:

> Tencent Hunyuan 3D 2.0 is licensed under the Tencent Hunyuan 3D 2.0 Community License Agreement, Copyright ©
> 2025 Tencent. All Rights Reserved. The trademark rights of "Tencent Hunyuan" are owned by Tencent or its
> affiliate.

### Concept images

- [SDXL base 1.0](https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0) and
  [SDXL-Lightning](https://huggingface.co/ByteDance/SDXL-Lightning): CreativeML Open RAIL++-M License. It lists uses
  that aren't allowed (its Attachment A), and anyone who shares the model must pass those restrictions on.
- [SDXL VAE (fp16 fix)](https://huggingface.co/madebyollin/sdxl-vae-fp16-fix): MIT License.

### Background removal

- **BiRefNet-lite** (cutouts for casts): MIT License.
- **u2net** (the crop check): Apache License 2.0.

Both come through [rembg](https://github.com/danielgatis/rembg#models).

### Extra views (optional, through ComfyUI)

[Qwen-Image-Edit-2511](https://huggingface.co/Qwen/Qwen-Image-Edit-2511) (used as
[unsloth's GGUF](https://huggingface.co/unsloth/Qwen-Image-Edit-2511-GGUF)), the
[multiple-angles LoRA](https://huggingface.co/fal/Qwen-Image-Edit-2511-Multiple-Angles-LoRA), the
[Lightning LoRA](https://huggingface.co/lightx2v/Qwen-Image-Edit-2511-Lightning), and the text encoder and VAE from
[Comfy-Org/Qwen-Image_ComfyUI](https://huggingface.co/Comfy-Org/Qwen-Image_ComfyUI): all Apache-2.0. You download
these yourself into ComfyUI.

## Other parts

- The **Python packages** keep their own licences (several are Apache-2.0, BSD or MIT; pymeshlab and mmgp are
  GPL-3.0).
- **model-viewer**, which shows the 3D models in the app, is Google's web component (Apache-2.0, see
  `caster\ui\vendor\model-viewer.LICENSE`).
