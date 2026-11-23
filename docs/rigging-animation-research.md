# Rigging and animation: research

Written 2026-11-23. Desk research only: web searches and the projects' own README pages. Nothing here has
been installed or run, and no figure here was measured on our hardware. Where a page doesn't say something, this
note says "not stated".

## The owner's answers (2026-11-23)

- Characters and animals must be riggable. Props: open question (see "Props" below).
- Preset clips, like the competing desktop app's Idle / Walk / Run, plus a planned route into Blender for the
  owner's own animation.
- Both GLB (web) and FBX (game engines). Splitting them into separate sub-items is fine.
- Rigging and animation get their own roadmap item or items, taken out of `later-layers`.

## The main finding: preset clips need a fixed skeleton

A clip like "Walk" is a list of rotations for named bones (hips, left thigh, and so on). It only plays on a
skeleton with those same bones, or one that can be mapped onto them (retargeting). So there are two kinds of
auto-rigger, and they suit different jobs:

| Kind | What it outputs | Preset clips? | Examples |
| --- | --- | --- | --- |
| Template-free | A new skeleton per model, generic bone names | No, not directly: each skeleton is different | UniRig, SkinTokens, Puppeteer, RigAnything, Anymate |
| Template | A fixed skeleton (for example a standard humanoid), fitted to the model | Yes: one clip library works for every model of that kind | Make-It-Animatable (humanoid), Mixamo, Pinocchio-style fitting |

For characters, a template rigger with a fixed humanoid skeleton is what makes preset clips work. Animals have no
equivalent off the shelf (see "Animals").

## Riggers found

| Project | Licence (as stated) | VRAM for inference (as stated) | Shapes | Output | Notes |
| --- | --- | --- | --- | --- | --- |
| SkinTokens / TokenRig (VAST-AI, paper Feb 2026) | Code MIT; weights MIT on the Hugging Face card | "at least 14 GB" | Any mesh; example is a giraffe | GLB, generated skeleton + skin weights | Successor to UniRig. Python 3.11, torch 2.7, CUDA 12.1+, flash-attn. Windows not stated. Can also skin an existing skeleton (`--use_skeleton`). |
| UniRig (VAST-AI, SIGGRAPH 2025) | MIT on the Hugging Face card; none in the GitHub README | "at least 8GB" | "humans, animals, objects" | FBX skeleton + skin, merged to GLB | Full checkpoint still listed as a future release. |
| Puppeteer (Seed3D, NeurIPS 2025) | Apache-2.0 per mirrors; not in the README | Not stated | Any mesh; example is a deer | Rig as text, FBX via bpy 4.2 | Also animates, but guided by a video, and the result is a rendered sequence, not a clip. Python 3.10, torch 2.1.1, CUDA 11.8. |
| Make-It-Animatable (CVPR 2025) | Apache-2.0 on the Hugging Face card | Not stated | Humanoids, predefined skeleton | Not checked | Paper says under a second per model. Its training data is Mixamo-derived. Code repository not checked yet. |
| RigAnything (Adobe Research, 2025) | Not checked | Not stated | Diverse assets, template-free | GLB | |
| Anymate (2025) | Not checked | Not stated | Generic objects (about 230K training objects) | Not checked | |

For comparison, the competing desktop app at shapecast.io says its rigging and animation (Idle, Walk, Run)
needs 12 GB or more of video memory. That is the vendor's own claim; there are no independent reviews.

**Against our RTX 2060 (6 GB):** both stated figures (SkinTokens 14 GB, UniRig 8 GB) are above 6 GB.
Make-It-Animatable and Puppeteer don't state a figure. Whether any of them runs on 6 GB with offloading or
smaller settings is unknown until it is tried, like the model fixture runs. This links to `bigger-gpu-preset`.

## Clip libraries found

- **Quaternius Universal Animation Library** (and Library 2, January 2026): CC0, 120+ humanoid clips on one
  universal humanoid rig, in glTF and FBX.
- **KayKit Character Animations:** CC0, 133 humanoid clips, glTF and FBX.
- **Animals:** no CC0 four-legged clip library was found. One source says retargeting a quadruped is much harder
  than a humanoid.

CC0 means the clips can be shipped inside the app with no attribution needed. Licences should still be checked
per pack before shipping.

## Animals

Nothing found gives animals the same easy route as humanoids. Possible routes, none tested:

1. **Our own animal skeleton and clips.** Make one four-legged skeleton and a few clips (idle, walk, run) in
   Blender, then fit that skeleton to each cast, for example by skinning it with SkinTokens' `--use_skeleton`
   mode or by a fitting step. This is the most work, but it gives real preset clips.
2. **Template-free rig, then map it.** Rig with a template-free model and map its bones onto our animal
   skeleton by position. Mapping can fail when the generated skeleton has a different number of legs, tails or
   spine bones.
3. **Rig only, no presets for animals at first.** Animals get a skeleton and go to Blender for animation.

Other animal body plans (birds, snakes, fish) would each need their own skeleton and clips.

## Props

Recommendation, not a decision: leave props out of the first version. Walk, Run and Idle don't apply to a chest
or a car. What props usually need is a few hinged or rotating parts (a lid, a door, wheels), which is a different
feature: splitting the model into parts and placing pivots. A template-free rigger may give that for free, but
the result isn't predictable. Could be a later sub-item.

## Things that have to come first or alongside

- **A cleaner, lighter mesh.** Casts are dense (the car was 274k faces) and sometimes in several pieces. The
  READMEs don't state mesh-size limits, so whether raw casts rig well is unknown. This is the retopology and
  triangle-budget part of `later-layers`.
- **A resting pose.** Template riggers usually prefer a T-pose or A-pose. Characters from a text prompt may be in
  any pose; Make-It-Animatable's paper says it handles arbitrary poses.
- **Export.** GLB holds skins and animation clips. FBX export of a rigged, animated model can be done with
  Blender, which the app already uses for the Blender edit route.
- **Viewing.** The app's viewer (model-viewer) plays animation clips stored in a GLB; it has not been tried with
  a rigged cast in Caster.Ink.
- **The Blender route.** Blender imports a rigged GLB with its armature and clips, so the owner's own animation
  could start from the rigged cast. SkinTokens notes one known import quirk: remove the `glTF_not_exported` node.

## Next step that would answer the biggest unknowns

A spike like the model fixture runs: on the RTX 2060, try a humanoid template rigger (Make-It-Animatable first)
and one template-free rigger (SkinTokens or UniRig) on 3 to 5 existing casts (a character, an animal, a
prop), with memory caps. Record VRAM peak, RAM, time, and whether a CC0 Walk clip plays on the humanoid result.
This uses the GPU, so it needs the owner's go-ahead and a free-GPU check first.

## Sources

- SkinTokens: https://github.com/VAST-AI-Research/SkinTokens, https://huggingface.co/VAST-AI/SkinTokens,
  https://arxiv.org/abs/2602.04805
- UniRig: https://github.com/VAST-AI-Research/UniRig, https://huggingface.co/VAST-AI/UniRig
- Puppeteer: https://github.com/Seed3D/Puppeteer, https://arxiv.org/abs/2508.10898
- Make-It-Animatable: https://huggingface.co/jasongzy/Make-It-Animatable, https://arxiv.org/abs/2411.18197
- RigAnything: https://research.adobe.com/publication/riganything-template-free-autoregressive-rigging-for-diverse-3d-assets
- Anymate: https://anymate3d.github.io, https://github.com/yfde/Anymate
- Quaternius: https://quaternius.com/packs/universalanimationlibrary.html,
  https://quaternius.com/packs/universalanimationlibrary2.html
- KayKit: https://kaylousberg.itch.io/kaykit-character-animations
- Competing app's claims: https://shapecast.io/
