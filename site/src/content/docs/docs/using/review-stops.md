---
title: Review stops
description: Brush the cutout before the shape is built, and choose which pieces to keep before texturing.
sidebar:
  order: 5
---

A cast can stop twice to let you fix things: once to check the **cutout** (the object with its background removed)
before the shape is built, and once to check the **pieces** of the shape before it's painted. Both are off by
default. Turn them on under **Clean-up** on the Create tab; Caster.Ink remembers the switches.

While a cast waits for you, the Queue tab lists it under **Waiting for you** with a **Review** button.

## Review cutout

*Review cutout: stop before the shape so you can brush the cutout.*

When the cutout is ready, **Review the cutout** shows it on a checkerboard. Nothing has used the GPU yet: the shape
is built from exactly what you see.

![Review the cutout: a potted cactus with its background removed, on a checkerboard, with the Erase and Restore brushes, zoom, brush size, Undo, Reset and Continue to shape.](../../../../assets/docs/review-cutout.png)

- **Erase** removes parts: background left behind, a stand, a shadow.
- **Restore** paints the original image back, for parts the background removal took away.
- **Brush size** sets the brush. A ring shows its size under the pointer.
- **Zoom:** scroll, or use − and +. The percentage button fits the whole image again. Up to 1600 %.
- **Move around** when zoomed: hold Space and drag, or drag with the right mouse button.
- **Magenta background** shows pale fringes that are hard to see on the checkerboard.
- **Undo** steps back one stroke; **Reset** goes back to the cutout as it was made.

Press **Continue to shape** when it looks right.

## Remove thin strands

*Remove thin strands that stick out of the outline* is on by default. It trims thin bits like single hairs or
whiskers from the cutout's outline before the shape is built, because those tend to come out as spiky geometry.

## Review shells

*Review shells: stop before texturing to keep or remove loose pieces.*

After the shape is built, **Review the pieces** shows it with each separate piece coloured: **grey stays, red is
removed**.

![Review the pieces: the cactus shape in grey, the size limit at 0.5 %, and the list: two pieces kept, one tiny piece of 2 faces marked to remove, with Texture it below.](../../../../assets/docs/review-pieces.png)

- Click a piece in the viewer, or in the list, to switch it between Keep and Remove. At least one piece has to stay.
- The list shows each piece's size in faces and as a share of the whole.
- **Remove pieces under (% of faces)** sets the size limit: smaller pieces are marked to remove. The default is
  0.5 %.
- Very tiny pieces aren't listed; the summary says how many there are. They're removed.

Press **Texture it** to paint the pieces you kept.

Without this stop, Caster.Ink removes pieces under 0.5 % of the faces by itself and keeps the rest. So a loose
piece bigger than that stays on the model. Use the stop when a part floats loose and should go, or when a small
part should stay.
