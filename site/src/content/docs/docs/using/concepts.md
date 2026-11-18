---
title: Concepts
description: Drawing concept images, the crop check, Draw 4 more, and picking the one to cast.
sidebar:
  order: 3
---

Concepts are the images Caster.Ink draws from your description. You pick one, and the model is built from it.

## Drawing

**Draw 4 concepts** (or Ctrl + Enter in the description box) draws four takes with SDXL-Lightning. Each take has
its own **seed**, the number that makes it come out the way it does; it's shown under the take, with a copy
button.

The first draw after starting Caster.Ink loads the concept model first. After that, each concept takes about
9 seconds on the development computer.

![Four concept takes of an oak barrel, each marked "good framing" with its seed.](../../../../assets/docs/concepts.png)

## The crop check

After drawing, Caster.Ink checks each take's framing:

- **✓ good framing** means the whole object is in the frame.
- **⚠** means it's likely cut off at an edge. It may still work.

The check looks at framing only. It can't tell whether a take is a good-looking object, or whether a hammer came
out as a picture of a hammer on a board.

## Draw 4 more

**Draw 4 more** adds four new takes with new seeds. The earlier takes stay, so you can compare all of them and pick
any. You can do this as often as you like.

## Picking

Click a take to select it, then **Cast selected**. Good concepts to pick:

- the whole object, on a plain background, nothing cut off;
- seen from a three-quarter angle, so the shape model sees the front and one side;
- no other objects, stands, boards or frames behind or under it: the shape model builds those too.

The concept you pick is kept with the cast in the Library, with all the other takes.

## How each take starts

Every style draws from plain noise. An earlier option, starting from noise with white edges, made objects smaller
and on white, but it put long or flat objects (hammers, swords, keys) on boards and plaques in every style, so it's
no longer used (2026-11-13).
