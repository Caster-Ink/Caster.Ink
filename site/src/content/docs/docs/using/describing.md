---
title: Describing an object and styles
description: How to write a prompt for Caster.Ink, and what each style adds to it.
sidebar:
  order: 1
---

## Writing the description

Caster.Ink draws one object on a plain background and turns it into a 3D model, so describe **one object**:

- **Name the object, its materials and its colours.** For example: *a weathered oak barrel bound with blackened
  iron hoops*, or *a treasure chest with gold trim*.
- **Leave out mood and lighting words.** Words like "dark fantasy" or "gothic" bring in heavy shadows, and shadows
  in the concept end up painted onto the model (tested on 2026-11-10).
- **Leave out the background and the camera.** Caster.Ink adds its own framing text to every prompt (below).
- **Shape words help with long, thin objects.** "a straight handle" or "a thick rectangular head" can keep a hammer
  from coming out curved or flat. Results still vary from seed to seed.

The counter under the box shows how many tokens the prompt uses. Long prompts are covered in
[Long prompts and weighting](/docs/using/long-prompts/).

## What Caster.Ink adds

The prompt the concept model gets is: the style's opening words, your description, the style's closing words, and
this framing text:

> the entire object fully visible and small in the frame, wide shot with lots of empty white space around it,
> isolated on a pure white background, centered, three-quarter view, flat even lighting

The framing keeps the whole object in view, on white, from a three-quarter angle, which is what the shape model
works best from.

## Styles

Pick one under **Style** on the Create tab. The batch queue has the same list under *Style for the whole batch*.
Caster.Ink remembers the last style you used.

| Style | Before your description | After your description |
|---|---|---|
| Freeform | 3D model of | (nothing) |
| Realistic | realistic 3D model of | true-to-life materials, matte surfaces |
| Hand-painted | stylized hand-painted 3D game asset of | painterly textures, fantasy game art |
| Toon | cartoon toon-shaded 3D model of | bold simple shapes, bright flat colors |
| Low poly | low poly 3D model of | flat-shaded faceted geometry, simple colors |
| Voxel | voxel art 3D model of | built from small cubes, blocky |
| Chibi | cute chibi 3D figure of | big head, small body, rounded shapes |
| Sci-fi | sci-fi 3D asset of | futuristic hard-surface design, panel lines, painted accents |
| Dark fantasy | 3D asset of | weathered, aged materials, charcoal and iron colors |
| Clay | claymation clay sculpture of | matte plasticine texture, handmade look |

Low poly doesn't come out very low poly. See [Known weak spots](/docs/help/known-weak-spots/).
