---
title: Export and the print check
description: Export a cast as STL or textured OBJ at a set height, and check it for 3D printing first.
sidebar:
  order: 9
---

In a cast's details in the [Library](/docs/using/library/), **Export for 3D printing** writes the model at a size
you choose.

## Exporting

1. **Height**: the printed height in millimetres, from 1 to 2000. The default is 100 mm. Width and depth follow from
   the model's proportions.
2. **Format**:
   - **STL**: the shape only, in millimetres, Z up (as slicers expect), standing on the build plate at Z = 0 and
     centred. Its front faces −Y.
   - **OBJ (textured, zipped)**: the model with its texture, in one zip so the files can't get separated. Same scale,
     Y up (the OBJ convention), bottom at Y = 0.
3. **Check printability** (below), then **Export**.

Caster.Ink asks where to save the file. A copy always goes into the cast's `exports\` folder too, so if you cancel
the save, the file is still there. (Started with `--browser`, there's no save dialog: the file goes into `exports\`
only.)

The textured model as a GLB file is `model.glb` in the cast's folder: **Open folder** shows it.

## The print check

**Check printability** checks the model at the height you set. It only reports; it doesn't change the model.

| Check | Passes when |
|---|---|
| Watertight and manifold | The surface is closed, and every edge joins exactly two faces. |
| Normals face outward | The faces are consistently oriented, pointing out. |
| No degenerate faces | There are no zero-area triangles. |
| No self-intersections | No surfaces pass through each other. |
| One solid piece | The model is a single piece. Loose pieces print as separate debris. |
| Flat base | At least 5 % of the model's footprint rests on the print bed. Less may need supports or a brim, or may tip over. |

![Export for 3D printing after Check printability: height 100 mm, STL, the printed size, six passed checks and the Export button.](../../../../assets/docs/print-check.png)

It also shows the printed size (width × depth × height). When a check warns (⚠), the button says **Export
anyway**: the warnings are advice, and slicers repair many of them.

Wall thickness isn't checked: your slicer handles that.

## Fixing problems

- **Several pieces**: cast again with [Review shells](/docs/using/review-stops/#review-shells) on, and remove the
  loose ones.
- **No flat base**: edit the shape in [Blender](/docs/using/blender/), for example cut the bottom flat, and import
  it back.
