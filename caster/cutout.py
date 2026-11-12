"""Clean a background-removed image before it becomes a shape.

Why (black cat test, 2026-11-07): the concept's bright backdrop bleeds several pixels into soft or out-of-focus
edges, so a black tail has a grey rim. Hunyuan's shape preprocessor then blends semi-transparent pixels onto white,
and colour under fully transparent pixels (white, from the old remover) bleeds in when the image is resized.

Steps:
1. Harden the edge: every pixel becomes fully opaque or fully transparent.
2. Remove thin strands (whiskers, single hairs) that stick out of the silhouette, optionally.
3. Drop small islands that are not connected to the object.
4. Take the backdrop out of the edge band. For each edge pixel, estimate how far its colour has moved from the
   local object colour toward the local backdrop colour, and undo that much. Colour differences in any other
   direction are real detail (gold trim, paint) and stay. If object and backdrop are similar, nothing changes.
5. Every transparent pixel gets the local object colour, so no backdrop colour is left anywhere in the image.
"""
import cv2
import numpy as np
from PIL import Image

ALPHA_THRESHOLD = 128        # alpha below this is background
SOLID_ALPHA = 250            # alpha at or above this can be trusted as pure object colour
BACKDROP_ALPHA = 8           # alpha at or below this is pure backdrop
REFERENCE_SIZE = 1024        # the pixel sizes below are for an image this big, and scale with it
STRAND_RADIUS_PX = 3         # strands up to about twice this wide are removed
EDGE_BAND_PX = 10            # how deep backdrop light is assumed to reach into the object (blurred edges reach far)
ISLAND_FRAC = 0.005          # islands smaller than this fraction of the largest part are dropped
MAX_STRAND_LOSS_FRAC = 0.20  # if strand removal would remove more than this, the object is thin: leave it alone
MIN_CONTRAST_SQ = 2700       # squared RGB distance (30 per channel): below this, object and backdrop look alike
MAX_REACH = 2.0              # edge pixels further than this many bands from solid object colour are left alone
OFF_LINE_OK = 20             # RGB distance from the object-backdrop line: up to here a pixel counts as a pure blend
OFF_LINE_MAX = 60            # from here on it counts as real detail and is left alone


def _disk(radius: int) -> np.ndarray:
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))


def _scaled(px: int, size: int) -> int:
    return max(1, round(px * size / REFERENCE_SIZE))


def _remove_strands(mask: np.ndarray, radius: int) -> np.ndarray:
    """Morphological opening, then grow back inside the original mask so that corners stay sharp."""
    opened = cv2.morphologyEx(mask, cv2.MORPH_OPEN, _disk(radius))
    regrown = cv2.dilate(opened, _disk(1), iterations=radius)
    return cv2.bitwise_and(regrown, mask)


def _drop_islands(mask: np.ndarray):
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if count <= 2:  # background + at most one part
        return mask, 0
    areas = stats[1:, cv2.CC_STAT_AREA]
    keep = np.flatnonzero(areas >= areas.max() * ISLAND_FRAC) + 1
    return ((np.isin(labels, keep)) * 255).astype(np.uint8), int(len(areas) - len(keep))


def _nearest_colour(rgb: np.ndarray, known: np.ndarray, blur: float):
    """Returns (float image where each pixel has the softened colour of the nearest known pixel, distance to it)."""
    dist, labels = cv2.distanceTransformWithLabels((~known).astype(np.uint8), cv2.DIST_L2, 5,
                                                   labelType=cv2.DIST_LABEL_PIXEL)
    colours = np.zeros((labels.max() + 1, 3), dtype=np.float32)
    colours[labels[known]] = rgb[known]
    return cv2.GaussianBlur(colours[labels], (0, 0), blur), dist


def _remove_backdrop(rgb: np.ndarray, edge: np.ndarray, obj: np.ndarray, backdrop: np.ndarray, reach: np.ndarray):
    """For `edge` pixels: undo the part of the colour that lies between the object and the backdrop colour."""
    pixels = rgb.astype(np.float32)
    toward = backdrop - obj
    contrast = (toward * toward).sum(-1)
    t = ((pixels - obj) * toward).sum(-1) / np.maximum(contrast, 1.0)
    t = np.clip(t, 0.0, 1.0)
    # A pixel well off the line between object and backdrop colour is real detail, not a blend of the two.
    off_line = np.sqrt((((pixels - obj) - t[..., None] * toward) ** 2).sum(-1))
    t *= np.clip((OFF_LINE_MAX - off_line) / (OFF_LINE_MAX - OFF_LINE_OK), 0.0, 1.0)
    t[(contrast < MIN_CONTRAST_SQ) | ~reach] = 0.0
    out = pixels.copy()
    out[edge] = pixels[edge] - t[edge, None] * toward[edge]
    return np.clip(out, 0, 255).round().astype(np.uint8), int(np.count_nonzero(t[edge] > 0.02))


def needs_background_removal(img: Image.Image) -> bool:
    if img.mode != "RGBA":
        return True
    return int(np.asarray(img.getchannel("A")).min()) == 255  # alpha channel present but fully opaque


def clean(rgba: Image.Image, source: Image.Image = None, remove_strands: bool = True, drop_islands: bool = True,
          alpha_threshold: int = ALPHA_THRESHOLD, strand_radius: int = None, edge_band: int = None):
    """`rgba` is the background remover's output, or a cutout edited by hand (then pass remove_strands=False and
    drop_islands=False, so nothing the user chose to keep is removed). `source` is the image it was made from: its
    colours are used when given, because the remover's own output has altered colours in soft pixels.

    Returns (cleaned RGBA image, report dict). The inputs are not changed.
    """
    arr = np.array(rgba.convert("RGBA"))
    alpha = arr[..., 3]
    rgb = np.array(source.convert("RGB")) if source is not None else arr[..., :3]
    size = max(alpha.shape)
    strand_radius = strand_radius if strand_radius is not None else _scaled(STRAND_RADIUS_PX, size)
    edge_band = edge_band if edge_band is not None else _scaled(EDGE_BAND_PX, size)
    report = {"alpha_threshold": alpha_threshold, "remove_strands": remove_strands, "strand_radius_px": strand_radius,
              "edge_band_px": edge_band, "soft_px": int(((alpha > 10) & (alpha < 245)).sum())}

    mask = ((alpha >= alpha_threshold) * 255).astype(np.uint8)
    before = int(np.count_nonzero(mask))
    if before == 0:
        return rgba.convert("RGBA"), {**report, "empty": True}

    report["strand_px_removed"] = 0
    report["strands_skipped"] = False
    if remove_strands:
        thinned = _remove_strands(mask, strand_radius)
        lost = before - int(np.count_nonzero(thinned))
        if lost / before > MAX_STRAND_LOSS_FRAC:  # a thin object (rope, antenna, wire frame), not stray hairs
            report["strands_skipped"] = True
        else:
            mask = thinned
            report["strand_px_removed"] = lost

    report["islands_removed"] = 0
    if drop_islands:
        mask, report["islands_removed"] = _drop_islands(mask)

    solid = (cv2.erode(mask, _disk(edge_band), borderValue=0) > 0) & (alpha >= SOLID_ALPHA)
    if not solid.any():  # a very thin object has no deep interior: use whatever is confidently opaque
        solid = mask > 0
        report["no_solid_interior"] = True
    soften = max(1.0, edge_band / 2)
    obj_colour, reach_px = _nearest_colour(rgb, solid, soften)

    edge = (mask > 0) & ~solid
    backdrop_px = cv2.erode(((alpha <= BACKDROP_ALPHA) * 255).astype(np.uint8), _disk(2), borderValue=255) > 0
    if backdrop_px.any():
        backdrop_colour, _ = _nearest_colour(rgb, backdrop_px, soften)
        out_rgb, changed = _remove_backdrop(rgb, edge, obj_colour, backdrop_colour, reach_px <= MAX_REACH * edge_band)
    else:  # the object fills the image: there is no backdrop to take out
        out_rgb, changed = rgb.copy(), 0
    outside = mask == 0
    out_rgb[outside] = np.clip(obj_colour[outside], 0, 255).round().astype(np.uint8)

    report["kept_px"] = int(np.count_nonzero(mask))
    report["edge_px"] = int(np.count_nonzero(edge))
    report["edge_px_decontaminated"] = changed
    return Image.fromarray(np.dstack([out_rgb, mask]), "RGBA"), report
