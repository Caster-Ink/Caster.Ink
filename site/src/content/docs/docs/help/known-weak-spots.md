---
title: Known weak spots
description: What Caster.Ink doesn't do well yet, and what helps.
sidebar:
  order: 2
---

| Weak spot | What helps |
|---|---|
| **The back and sides are guessed** from a single front image, so they can be wrong. | [Extra views](/docs/using/extra-views/). |
| **Shadows and highlights get painted on.** Whatever light is in the image ends up in the texture. | Avoid mood words like "gothic" in the prompt; with Extra views, *Even out the lighting on the front first*. |
| **Extra views can come out darker on the back and one side** than on the front. | **Match front light** on that view. |
| **A "side" view sometimes comes out as a three-quarter view**, which confuses the shape. | **Redo** it, or **Clear** it and build from the others. |
| **Long, thin or flat objects** (hammers, swords, keys) sometimes come out mounted on a board or plaque. | Draw more takes; describe the shape ("a straight handle", "a thick rectangular head"); try another style. |
| **The crop check only checks framing.** It can't tell a good object from a bad one. | Look at the takes yourself, especially with Auto-pick in a batch. |
| **Thin parts such as whiskers** can come out as spiky geometry. | *Remove thin strands* (on by default) trims some; brush the rest away in [Review cutout](/docs/using/review-stops/). |
| **Loose floating pieces** bigger than 0.5 % of the faces stay on the model. | [Review shells](/docs/using/review-stops/#review-shells). |
| **The Low poly style doesn't come out very low poly.** | None yet. |
| **Library thumbnails show the input image**, not a render of the model. | Open the cast to see the model. |
| **One graphics card tested.** Only an RTX 2060 (6 GB) on Windows 11. | Reports from other cards are welcome. |
