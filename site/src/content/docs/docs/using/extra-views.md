---
title: Extra views and Solid windows
description: Make back and side views before the shape is built, even out the lighting, and keep glass from turning into holes.
sidebar:
  order: 6
---

Normally the shape and the texture come from one front image, so the back and sides are guessed. **Extra views**
makes back and side views of the object first, with Qwen-Image-Edit 2511 through ComfyUI, and builds the shape from
all of them with Hunyuan3D-2mv.

It's slow: about 28 minutes per object on the development computer, against about 4 for a plain cast. It also needs
a lot of memory (about 18 GB of free RAM while the views are made).

## What you need

- **Hunyuan3D-2mv**, ticked on the [setup screen](/docs/getting-started/first-start/) (4.6 GB).
- **ComfyUI** (Comfy Desktop, the portable build or a manual install) with the
  [ComfyUI-GGUF](https://github.com/city96/ComfyUI-GGUF) custom node.
- These files in ComfyUI's models folder:
  - `unet\qwen-image-edit-2511-Q4_K_M.gguf`
  - `text_encoders\qwen_2.5_vl_7b_fp8_scaled.safetensors`
  - `vae\qwen_image_vae.safetensors`
  - `loras\qwen-image-edit-2511-multiple-angles-lora.safetensors`
  - `loras\Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors`

Caster.Ink starts its own private ComfyUI in the background and doesn't change your ComfyUI's settings, input or
output folders. The [ComfyUI section in Settings](/docs/settings/#comfyui) says what's missing.

## The switches

Under **Better backs** on the Create tab. *Extra views* and *Solid windows* start off every time you open
Caster.Ink; the others are remembered.

| Switch | What it does |
|---|---|
| **Extra views** | Makes back, left and right views before the shape. About 28 min per object. |
| **Review views** (on) | Stops so you can check the views, redo them or add your own. |
| **Even out the lighting on the front first** (on) | Relights the front image with soft, even light, so shadows and highlights don't get painted on. |
| **Back and one side only** | Makes the back and the right side only. About 22 min. |
| **Solid windows** | For things with glass, like vehicles: fills see-through windows on the side views so they don't become holes in the shape. About 5.4 min per side. |

## Review views

With *Review views* on, the cast stops at **Extra views**: the front (relit or original) and a slot for each view.
At first the slots are empty.

![Extra views for a white sports car: the relit front, then the back, left and right side views made by Qwen (the sides with solid glass), each with its buttons, and Continue to shape.](../../../../assets/docs/extra-views.png)

- **Make the views** makes every empty slot with Qwen. The button says how many and about how long (each view
  takes about 5.6 minutes).
- **Use my image** puts your own picture in a slot, for example a photo of the real back. It's cut out like any
  image. You can also drop an image on an empty slot.
- **Redo** makes that view again with a new seed.
- **Match front light** makes that view as bright as the front, with the same overall colour, without changing its
  details. It takes under a second. **Undo light match** puts the view's own image back.
- **Make glass solid** runs the Solid windows step on that view (about 5.4 minutes).
- **Clear** empties the slot. A slot left empty isn't used: the shape is built from the views that are there. This
  helps when one view came out wrong, for example a "side" view that's really a three-quarter view.

Press **Continue to shape** when the views look right. It needs the front and at least one other view.

Without *Review views*, the views are made and the cast goes on by itself.

## Tips

- A side view that comes out as a three-quarter view confuses the shape. Redo it, or Clear it and build from the
  others.
- If the back or a side is much darker than the front, try **Match front light** on it.
- Views are painted onto the model, so a wrong colour in a view shows on the model.
