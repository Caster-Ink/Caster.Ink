---
title: The Library
description: Every cast is kept in the Library with its prompt, seed and settings.
sidebar:
  order: 8
---

The **Library** tab shows every cast, newest first. **Search prompts…** filters them by their description.

![The Library: a grid of casts with their pictures, prompts, styles, dates and a Done tag, and the search box above.](../../../../assets/docs/library.png)

Click a cast to open its details.

## A cast's details

![A cast's details: the model on the left; on the right the prompt, the facts, the full concept prompt, the takes, Export for 3D printing, Edit the shape in Blender, and the buttons.](../../../../assets/docs/library-detail.png)

- The **model**, to turn and zoom, the **prompt** (with a copy button), the style and the date.
- The **facts**: how long it took, faces, seed, the take you picked, peak GPU memory.
- The **full concept prompt**: exactly what the concept model was given, with the style's words and the framing
  text added (see [Describing an object](/docs/using/describing/#what-casterink-adds)), with a copy button.
- The **takes**: all concept images drawn for it. The one that was cast has an orange frame.
- [Export for 3D printing](/docs/using/export/) and [Edit the shape in Blender](/docs/using/blender/).

The buttons:

| Button | What it does |
|---|---|
| **Open in Create** | Opens the cast on the Create tab, for example to draw more concepts for it. |
| **Re-cast, same seed** | Casts the same image again with the same seed, as a new Library entry. Useful after changing switches such as the review stops. |
| **Re-cast, new seed** | Casts the same image again with a new seed, as a new Library entry. |
| **Open folder** | Opens the cast's folder in File Explorer. |
| **Delete…** | Asks first, then moves the cast's folder to the Recycle Bin. |

A re-cast uses the switches as they're set on the Create tab at that moment. The original stays.

## What's in a cast's folder

Each cast is a folder in the library folder, named after its date and prompt:

| File | What it is |
|---|---|
| `model.glb` | The textured model |
| `shape.glb`, `shape_clean.glb` | The shape before and after loose pieces were removed (no texture) |
| `input_nobg.png` | The image the shape was built from, background removed |
| `concepts\take_1.png`, … | The concept images |
| `views\` | The extra views, when Extra views was used |
| `exports\` | Every export you made |
| `recipe.json` | The prompt, style, seeds and settings |

`model.glb` opens in most 3D programs, Blender among them.

## Where the library is

By default, `library\` in the install folder (or in the project folder, when running from source). Settings can
point it somewhere else: see [Settings: Library folder](/docs/settings/#library-folder).
