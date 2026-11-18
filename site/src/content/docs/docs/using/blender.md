---
title: The Blender round trip
description: Export a cast's shape, edit it in Blender (or another 3D program), and import it back to be painted.
sidebar:
  order: 10
---

You can edit a cast's shape in Blender, or any program that reads and writes GLB, OBJ or STL, and bring it back.
Caster.Ink then paints the edited shape as a new Library entry. Your original stays.

## 1. Export the shape

In the cast's details in the [Library](/docs/using/library/), under **Edit the shape in Blender**:

- **Export shape (GLB)** or **Export shape (OBJ)**: the shape without texture.

Caster.Ink asks where to save it; a copy also goes into the cast's `exports\` folder.

## 2. Edit it

Open it in Blender (*File → Import → glTF 2.0* or *Wavefront (.obj)*) and edit the shape: cut the base flat, fix a
dent, remove a part, join pieces.

- **Keep the model facing the same way.** The texture is painted from the original front image, so it has to line
  up with it. Size and position don't matter.
- Export as GLB, OBJ or STL.

:::tip
On the demo's cactus, exporting from Blender **with** normals split about 302,000 vertices into 1.68 million and
made the file grow from 10.9 to 47.5 MB. Exporting without normals kept it small. Caster.Ink only reads the shape.
:::

## 3. Import it back

Press **Import edited shape…** in the same cast's details and pick the file. Caster.Ink:

1. reads the shape (STL files are turned from Z up to Y up),
2. makes a new Library entry, marked *edited shape*,
3. paints it with the original cast's cutout, its extra views if it had them, and its seed: about 3 minutes on the
   development computer, when the GPU is free.

Every piece in your edited shape is kept: pieces there are taken to be on purpose. The original cast isn't changed.
