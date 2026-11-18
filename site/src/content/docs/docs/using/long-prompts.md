---
title: Long prompts and weighting
description: The token counter, chunks of 75 tokens, and the weighting syntax (text:1.3) and word+.
sidebar:
  order: 2
---

## The token counter

The concept model reads text in **tokens**, pieces of words. The counter under the description box counts your
words **plus** the style's words and the framing text, because the model reads all of it. For example:

> 58/225 tokens

- **Up to 225 tokens are used**, in up to 3 chunks of 75. When a prompt needs more than one chunk, the counter says
  so (*· 2 chunks*), and the description box tints the text that falls in chunk 2 and chunk 3 in different colours.
- A chunk ends after a comma when there's one in its last 20 tokens, so a phrase isn't cut in half.
- **Anything past 225 tokens is cut off.** The counter turns into a warning (⚠) and quotes the part that's dropped,
  and that part is tinted in the box.
- *framing in chunk 2* (or *chunks 2–3*) means your description is long enough to push Caster.Ink's framing text
  into a later chunk. *framing cut off* is a warning: the framing didn't fit, so the object may not come out whole
  and on white.

The batch queue shows one counter line per prompt.

## Weighting

Weighting makes parts of the prompt count for more or less. It's off by default. Turn on the **Weighting** switch
under the description box (the batch queue has its own). Hover over the switch for a quick reference.

| You write | It means |
|---|---|
| `(text:1.3)` | the text in brackets gets weight 1.3 |
| `word+` | that word ×1.1; `word++` ×1.21, and so on |
| `word-` | that word ×0.9 per sign |
| `(phrase)++` | the same signs, for a group of words |

- Weights multiply when they're combined or nested, and every final weight is kept between 0 and 2. The counter
  says *weights clamped to 0–2* when one went outside that.
- `+` and `-` only count when a space, comma, full stop or the end of the prompt comes next. So *two-handed* and
  *sci-fi* stay plain words.
- Brackets only mean something in those two forms. Any other brackets, including unmatched ones, are plain text.
- With the switch off, everything is plain text, signs and brackets included.

Weighting changes how much the model attends to those words. It doesn't guarantee the result: in tests with a war
hammer's head weighted 1.3 and 1.6, the seed decided the layout more than the weight did (2026-11-14).
