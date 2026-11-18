---
title: Your first cast
description: From a description to a textured 3D model in the Library, step by step.
sidebar:
  order: 7
---

This walks through one cast with the default settings: describe an object, pick a concept, get a model.

## 1. Describe it

On the **Create** tab, type a short description in **Describe it**, for example:

> a weathered oak barrel bound with blackened iron hoops

Describe one object, its materials and its colours. Words about mood (like "gothic") tend to bring in heavy
shadows, which end up painted onto the model. More in
[Describing an object](/docs/using/describing/).

Pick a **Style** (Freeform is the default). Leave the switches under *Clean-up* and *Better backs* as they are for
now.

## 2. Draw concepts

Press **Draw 4 concepts** (or Ctrl + Enter in the description box). The first time, loading the concept model
takes a while; after that each concept takes about 9 seconds on the development computer.

Four takes appear under **Pick a concept**, each with its seed. The crop check marks them:

- **✓**: the whole object is in the frame.
- **⚠**: it's likely cut off. It may still work.

![Four concept takes of an oak barrel, each marked "good framing" with its seed; take 1 is selected, with Cast selected and Draw 4 more below.](../../../../assets/docs/concepts.png)

None you like? **Draw 4 more** adds four new takes; the earlier ones stay. See [Concepts](/docs/using/concepts/).

## 3. Cast

Click the take you want, then press **Cast selected**. The progress bar lists the steps as they run:

1. Loading the 3D models
2. Removing the background
3. Building the shape
4. Removing loose pieces
5. Reducing faces
6. Painting textures
7. Saving

On the development computer a cast takes about 4 minutes. The progress bar shows the time so far and an estimate
of the time left. You can keep using the app meanwhile. **Cancel (after this stage)** stops the cast once the step
that's running has finished.

![A cast in progress: the steps so far are ticked, "Building the shape" is running, with the elapsed time and an estimate of the time left.](../../../../assets/docs/cast-progress.png)

## 4. Look at the result

The finished model turns slowly in the viewer. Drag to turn it, scroll to zoom. **Textured** and **Shape only**
switch between the painted model and the bare shape.

Under the viewer are the facts: how long the concepts and the cast took, the number of faces, the seed, the take
you picked, the peak GPU memory and the style.

![The finished oak barrel model in the viewer, with the Textured and Shape only switch, the facts below it, and the Open folder, Re-cast and New cast buttons.](../../../../assets/docs/cast-result.png)

- **Open folder** opens the cast's folder in File Explorer.
- **Re-cast (new seed)** casts the same image again with a different seed, as a new Library entry; the original
  stays. It uses the switches as they're set on the Create tab at that moment.
- **New cast** clears the Create tab for the next object.

## 5. Find it in the Library

Every cast is saved in the **Library** tab, with its prompt, seed and settings. From there you can export it, check
it for 3D printing, or edit its shape in Blender. See [The Library](/docs/using/library/) and
[Export and the print check](/docs/using/export/).

## Next

- Not happy with the back of the model? Try [Extra views](/docs/using/extra-views/).
- Want to fix the cutout or drop stray pieces? Turn on the [review stops](/docs/using/review-stops/).
- Have your own picture? [Cast from an image](/docs/using/from-image/).
