"""Match an extra view's light to the relit front: brightness and overall colour, on the CPU, in under a second.

Made views often come out much darker than the relit front, and the paint step puts those dark views on the model.
This moves the view's object pixels, in Lab, to the front's mean and spread on each of L, a and b (way B2, chosen on
2026-11-14 after spike/view_light_check.py and spike/view_relight_check.py: results in spike/results/20261114-210709_view_light).
Shapes, lines and details stay exactly where they are; the light direction baked into the view stays too.
"""
import numpy as np
from PIL import Image
from skimage import color

ALPHA_MIN = 128  # object pixels, the same threshold the cutout uses


def _object(rgba: Image.Image):
    arr = np.asarray(rgba.convert("RGBA"))
    mask = arr[..., 3] >= ALPHA_MIN
    return arr, mask


def _lab(pixels: np.ndarray) -> np.ndarray:
    """(N, 3) uint8 RGB -> (N, 3) Lab."""
    return color.rgb2lab(pixels.reshape(-1, 1, 3) / 255.0).reshape(-1, 3)


def match_to_front(view: Image.Image, front: Image.Image) -> Image.Image:
    """The view with its object pixels moved to the front's Lab mean and spread. Alpha and other pixels are unchanged."""
    arr, mask = _object(view)
    f_arr, f_mask = _object(front)
    if not mask.any():
        raise ValueError("this view has no object in it to match")
    if not f_mask.any():
        raise ValueError("the front image has no object in it to match to")
    obj = _lab(arr[..., :3][mask])
    ref = _lab(f_arr[..., :3][f_mask])
    mean, spread = obj.mean(0), obj.std(0)
    obj = (obj - mean) * (ref.std(0) / np.maximum(spread, 1e-6)) + ref.mean(0)
    obj[:, 0] = obj[:, 0].clip(0, 100)
    rgb = color.lab2rgb(obj.reshape(-1, 1, 3)).reshape(-1, 3).clip(0, 1)
    out = arr.copy()
    out[..., :3][mask] = (rgb * 255).round().astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def on_white(rgba: Image.Image) -> Image.Image:
    white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    white.alpha_composite(rgba.convert("RGBA"))
    return white.convert("RGB")
