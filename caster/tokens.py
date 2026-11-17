"""Splits the concept prompt into the chunks the concept model reads, and counts them for the UI.

SDXL's text encoders read 77 tokens at a time: a start marker, 75 tokens and an end marker. Caster encodes a
long prompt as up to MAX_CHUNKS chunks of 75 tokens and joins them (engines/concept.py), so the counter and
the engine both use prepare() here: what the counter shows is what the model gets. Anything past the last
chunk is cut off. Counts here leave out the two markers.
"""
import threading

from . import config, weights

CHUNK = 75
MAX_CHUNKS = 3
LIMIT = CHUNK * MAX_CHUNKS
LOOKBACK = 20  # a chunk may end this many tokens early, to end on a comma

_lock = threading.Lock()
_tokenizer = None
_comma = None


def tokenizer_dir():
    from . import downloads
    from .engines.concept import BASE
    snapshots = config.MODELS / "hf" / "hub" / "models--stabilityai--stable-diffusion-xl-base-1.0" / "snapshots"
    pinned = snapshots / (downloads.revision(BASE) or "") / "tokenizer"  # the revision the engine loads
    if pinned.is_dir():
        return pinned
    found = sorted(snapshots.glob("*/tokenizer"))  # a models folder from before revisions were pinned
    if not found:
        raise ValueError("the concept model's tokenizer isn't on disk")
    return found[0]


def _load():
    """The fast tokenizer, for its character offsets. Its ids match CLIPTokenizer's (tested in test_tokens.py),
    and SDXL's two tokenizers share one vocabulary (same vocab.json and merges.txt), so these ids serve both."""
    global _tokenizer, _comma
    with _lock:
        if _tokenizer is None:
            from transformers import CLIPTokenizerFast
            tok = CLIPTokenizerFast.from_pretrained(str(tokenizer_dir()), local_files_only=True)
            # Long prompts are tokenized whole on purpose and chunked here; this stops the "longer than 77" warning.
            # Only this copy: the engine pads with the pipeline's own tokenizers, which keep 77.
            tok.model_max_length = 10 ** 6
            ids = tok(",", add_special_tokens=False).input_ids
            if len(ids) != 1:
                raise ValueError(f"expected ',' to be one token, got {ids}")
            _tokenizer, _comma = tok, ids[0]
    return _tokenizer


def comma_id() -> int:
    _load()
    return _comma


def split(ids: list, comma_id: int) -> list:
    """Splits content token ids (no markers) into chunks of at most CHUNK ids.

    Where a comma falls in the last LOOKBACK ids of a 75-id window, the chunk ends right after that comma, so a
    phrase isn't cut in half. Otherwise the chunk ends at exactly CHUNK ids. No ids gives one empty chunk.
    """
    if not ids:
        return [[]]
    chunks, start = [], 0
    while start < len(ids):
        end = min(start + CHUNK, len(ids))
        if end < len(ids):  # more follows: end on the last comma in the lookback, if there is one
            for i in range(end - 1, max(start, end - LOOKBACK) - 1, -1):
                if ids[i] == comma_id:
                    end = i + 1
                    break
        chunks.append(ids[start:end])
        start = end
    return chunks


def prepare(text: str, weighting: bool = False) -> dict:
    """The chunks the concept model reads for this full prompt, with each token's weight.

    Returns ids and weights per kept chunk, the parse (for mapping back to the original text), each content
    token's offsets in the plain text, and how many tokens were kept and in total.
    """
    tok = _load()
    parsed = weights.parse(text) if weighting else weights.unweighted(text)
    enc = tok(parsed.plain, add_special_tokens=False, return_offsets_mapping=True)
    ids, offsets = enc.input_ids, enc.offset_mapping
    tw = [parsed.weights[s] if s < len(parsed.weights) else 1.0 for s, _ in offsets]
    all_chunks = split(ids, _comma)
    kept, chunk_w, starts, pos = all_chunks[:MAX_CHUNKS], [], [], 0
    for c in all_chunks:
        starts.append(pos)
        pos += len(c)
    for c, s in zip(kept, starts):
        chunk_w.append(tw[s:s + len(c)])
    return {"chunks": kept, "weights": chunk_w, "parsed": parsed, "offsets": offsets,
            "starts": starts[:len(kept)], "kept": sum(len(c) for c in kept), "total": len(ids)}


def count(text: str, weighting: bool = False, parts: dict = None) -> dict:
    """What the counter shows for this full prompt.

    parts (from styles.parts) says where the user's own text and the framing sit in it; without it the whole
    text counts as the user's, with no framing. ranges and cut_at are in the user's own typed text.
    """
    p = prepare(text, weighting)
    parsed, offsets = p["parsed"], p["offsets"]
    parts = parts or {"user_start": 0, "user_len": len(text), "user_shift": 0, "framing_start": None}
    u0, ulen, shift = parts["user_start"], parts["user_len"], parts["user_shift"]

    def src(token_index):  # where a token starts, in the full prompt
        return parsed.source[offsets[token_index][0]]

    def edge(token_index):  # just after the last kept character before this token, so a removed "(" goes with it
        o = offsets[token_index][0]
        return parsed.source[o - 1] + 1 if o > 0 else 0

    def typed(full_index):  # an index in the full prompt, as an index in the typed text, clipped to it
        return min(max(full_index - u0, 0), ulen) + shift

    # chunk k covers the typed text from its edge up to the next chunk's edge
    edges = [0 if k == 0 else typed(edge(s)) for k, s in enumerate(p["starts"])]
    cut_full = edge(p["kept"]) if p["total"] > p["kept"] else None
    end = typed(cut_full) if cut_full is not None else ulen + shift
    edges.append(end)
    ranges = [[a, b] if b > a else None for a, b in zip(edges, edges[1:])]
    cut_at = typed(cut_full) if cut_full is not None and cut_full < u0 + ulen else None

    framing = None
    fs = parts.get("framing_start")
    if fs is not None:
        in_chunks = [k + 1 for k, s in enumerate(p["starts"])
                     for t in range(s, s + len(p["chunks"][k])) if src(t) >= fs]
        cut = any(src(t) >= fs for t in range(p["kept"], p["total"]))
        framing = {"first": min(in_chunks) if in_chunks else None,
                   "last": max(in_chunks) if in_chunks else None, "cut": cut}

    dropped = text[cut_full:].strip() if cut_full is not None else ""
    return {"tokens": p["total"], "limit": LIMIT, "chunks": len(p["chunks"]), "max_chunks": MAX_CHUNKS,
            "over": p["total"] > p["kept"], "dropped": dropped, "clamped": parsed.clamped,
            "ranges": ranges, "cut_at": cut_at, "framing": framing}
