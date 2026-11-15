"""Match front light: the colour maths on its own (CPU, small synthetic images)."""
import numpy as np
import pytest
from PIL import Image
from skimage import color

from caster import lightmatch


def cutout(rgb_fn, size=96, seed=0):
    """An RGBA image: a disc of object pixels from rgb_fn, and bright green under alpha 0 outside it."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[:size, :size]
    disc = (yy - size / 2) ** 2 + (xx - size / 2) ** 2 < (size * 0.4) ** 2
    arr = np.zeros((size, size, 4), np.uint8)
    arr[..., :3] = (0, 255, 0)
    arr[..., :3][disc] = rgb_fn(rng, int(disc.sum()))
    arr[..., 3][disc] = 255
    return Image.fromarray(arr, "RGBA"), disc


def lab_of(img, mask):
    return color.rgb2lab(np.asarray(img.convert("RGB"))[mask].reshape(-1, 1, 3) / 255.0).reshape(-1, 3)


def dark_view(rng, n):
    return np.clip(rng.normal((60, 35, 25), 12, (n, 3)), 0, 255).astype(np.uint8)


def bright_front(rng, n):
    return np.clip(rng.normal((120, 90, 72), 25, (n, 3)), 0, 255).astype(np.uint8)


def test_a_dark_view_gets_the_fronts_brightness_and_colour():
    view, vmask = cutout(dark_view, seed=1)
    front, fmask = cutout(bright_front, seed=2)
    out = lightmatch.match_to_front(view, front)
    got, want = lab_of(out, vmask), lab_of(front, fmask)
    assert np.allclose(got.mean(0), want.mean(0), atol=1.0)
    assert np.allclose(got.std(0), want.std(0), atol=1.0)
    assert lab_of(view, vmask)[:, 0].mean() < want[:, 0].mean() - 10  # it really was darker before


def test_alpha_and_pixels_outside_the_object_stay_the_same():
    view, vmask = cutout(dark_view, seed=3)
    front, _ = cutout(bright_front, seed=4)
    before, after = np.asarray(view), np.asarray(lightmatch.match_to_front(view, front))
    assert after.shape == before.shape
    assert np.array_equal(after[..., 3], before[..., 3])
    assert np.array_equal(after[~vmask], before[~vmask])
    assert not np.array_equal(after[vmask], before[vmask])


def test_a_view_with_no_object_is_refused():
    empty = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    front, _ = cutout(bright_front)
    with pytest.raises(ValueError, match="no object"):
        lightmatch.match_to_front(empty, front)
    with pytest.raises(ValueError, match="front"):
        lightmatch.match_to_front(front, empty)


def test_on_white_puts_the_object_on_white():
    view, vmask = cutout(dark_view)
    white = np.asarray(lightmatch.on_white(view))
    assert white.shape[2] == 3 and (white[~vmask] == 255).all()
