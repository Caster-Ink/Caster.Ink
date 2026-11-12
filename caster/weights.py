"""Prompt weighting: reads the weighting operators when the Weighting switch is on.

The forms (decided with the user, 2026-11-11):
    (text:1.3)      the group gets weight 1.3
    word+  word-    x1.1 per +, x0.9 per -
    (phrase)++      the same, for a group
A trailing run of + or - only counts when a space, comma, full stop or the end of the prompt comes next, so
"two-handed" and "sci-fi" stay plain. Those two forms are the only time parentheses mean anything; all other
parentheses, unmatched ones included, are plain text. Weights multiply when combined or nested, and every
final weight is clamped to 0-2.

This module only works on characters: no torch or tokenizer here. tokens.py gives each token the weight of
its first character.
"""
import re
from typing import NamedTuple

UP, DOWN = 1.1, 0.9
LOW, HIGH = 0.0, 2.0

_EXPLICIT = re.compile(r":\s*([0-9]*\.?[0-9]+)\s*$")  # the ":1.3" at the end of a group's content
_SUFFIX = re.compile(r"[+-]+(?=[\s,.]|$)")             # a sign run followed by a boundary
_WORD = re.compile(r"(?<![^\s(),.])([^\s(),.]*?[^\s(),.+\-])([+-]+)(?=[\s,.]|$)")


class Parsed(NamedTuple):
    plain: str        # the text with the operators taken out
    weights: list     # one weight per character of plain
    source: list      # for each character of plain, its index in the original text
    spans: list       # (start, end, weight) runs in plain where the weight isn't 1.0
    clamped: bool     # True if any weight was outside 0-2 before clamping


def _signs(run: str) -> float:
    return UP ** run.count("+") * DOWN ** run.count("-")


def parse(text: str) -> Parsed:
    n = len(text)
    weight = [1.0] * n
    removed = [False] * n

    def scale(start, end, w):
        for i in range(start, end):
            weight[i] *= w

    # Parenthesis groups. Unmatched ones are left alone and stay plain text.
    stack = []
    for i, ch in enumerate(text):
        if ch == "(":
            stack.append(i)
        elif ch == ")" and stack:
            o = stack.pop()
            inner_end, w, used = i, 1.0, False
            m = _EXPLICIT.search(text, o + 1, i)
            if m and m.start() > o + 1:  # "(:1.3)" with nothing to weight stays plain
                inner_end, w, used = m.start(), float(m.group(1)), True
            s = _SUFFIX.match(text, i + 1)
            if s:
                w *= _signs(s.group())
                used = True
                for j in range(s.start(), s.end()):
                    removed[j] = True
            if used:
                removed[o] = removed[i] = True
                for j in range(inner_end, i):
                    removed[j] = True
                scale(o + 1, inner_end, w)

    # word+ and word-
    for m in _WORD.finditer(text):
        if any(removed[j] for j in range(m.start(2), m.end(2))):
            continue  # those signs already belong to a group
        scale(m.start(1), m.end(1), _signs(m.group(2)))
        for j in range(m.start(2), m.end(2)):
            removed[j] = True

    clamped = False
    plain, weights, source = [], [], []
    for i, ch in enumerate(text):
        if removed[i]:
            continue
        w = weight[i]
        if w < LOW or w > HIGH:
            clamped = True
            w = min(max(w, LOW), HIGH)
        plain.append(ch)
        weights.append(round(w, 6))
        source.append(i)

    spans = []
    for i, w in enumerate(weights):
        if w == 1.0:
            continue
        if spans and spans[-1][1] == i and spans[-1][2] == w:
            spans[-1] = (spans[-1][0], i + 1, w)
        else:
            spans.append((i, i + 1, w))
    return Parsed("".join(plain), weights, source, spans, clamped)


def unweighted(text: str) -> Parsed:
    """The Weighting switch is off: the text as-is, every weight 1.0."""
    return Parsed(text, [1.0] * len(text), list(range(len(text))), [], False)
