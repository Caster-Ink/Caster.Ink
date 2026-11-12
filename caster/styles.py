"""Style presets (caster/styles.json) and the concept prompt they produce."""
import json
from pathlib import Path

STYLES_FILE = Path(__file__).resolve().parent / "styles.json"


def load(path: Path = STYLES_FILE) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {"framing": data["framing"], "styles": data["styles"]}


def full_prompt(prompt: str, style_id: str, data: dict) -> str:
    style = next((s for s in data["styles"] if s["id"] == style_id), None)
    if style is None:
        raise ValueError(f"unknown style: {style_id}")
    return f"{style['lead']}{prompt.strip()}{style['tail']}, {data['framing']}"


STARTS = ("noise", "white_edges")  # the same as engines/concept.py STARTS


def concept_start(style_id: str, data: dict) -> str:
    """How a new take in this style begins (the style's "start" in styles.json). Missing means plain noise."""
    style = next((s for s in data["styles"] if s["id"] == style_id), None)
    if style is None:
        raise ValueError(f"unknown style: {style_id}")
    start = style.get("start", "noise")
    if start not in STARTS:
        raise ValueError(f"style {style_id}: unknown start {start!r} (use one of {', '.join(STARTS)})")
    return start


def parts(prompt: str, style_id: str, data: dict) -> dict:
    """Where the pieces sit in full_prompt(prompt, ...), for the token counter.

    user_start and user_len: the user's text (after .strip()) in the full prompt. user_shift: how many leading
    spaces .strip() took off, so an index in the full prompt can be turned back into one in the typed text.
    framing_start: where the framing text begins.
    """
    full = full_prompt(prompt, style_id, data)
    style = next(s for s in data["styles"] if s["id"] == style_id)
    return {"user_start": len(style["lead"]), "user_len": len(prompt.strip()),
            "user_shift": len(prompt) - len(prompt.lstrip()), "framing_start": len(full) - len(data["framing"])}
