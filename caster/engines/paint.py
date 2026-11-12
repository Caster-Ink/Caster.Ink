"""Texture with extra views: Hunyuan's paint steps, using Qwen's views for broad colour only.

Tested 2026-11-09 (spike/results/relit_colour). Pasting Qwen's views on directly left patches, because they don't line up exactly with the mesh. So
the texture model's own views keep the detail, and each one's broad colour is moved to match Qwen's. The light-removal step is skipped: it made
already-relit images pale and blotchy.
"""
import cv2
import numpy as np
from PIL import Image

SIGMA_PX = 40  # at 2048 px: colour differences broader than this come from Qwen, finer detail stays the texture model's
RIM_PX = 6     # the edge of each view's outline is left out of the comparison


def on_white(image: Image.Image) -> Image.Image:
    rgba = image.convert("RGBA")
    white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    white.alpha_composite(rgba)
    return white.convert("RGB")


def mesh_mask(paint, elev, azim) -> np.ndarray:
    """Where the mesh covers this camera's picture: the only pixels that don't change with the background colour."""
    a = np.asarray(paint.render.render_normal(elev, azim, use_abs_coor=True, bg_color=[0, 0, 0], return_type="pl").convert("RGB")).astype(np.int32)
    b = np.asarray(paint.render.render_normal(elev, azim, use_abs_coor=True, bg_color=[1, 1, 1], return_type="pl").convert("RGB")).astype(np.int32)
    return np.abs(a - b).sum(-1) < 30


def bbox(mask: np.ndarray):
    ys, xs = np.nonzero(mask)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def align(rgba: Image.Image, mask: np.ndarray):
    """The view, resized so its outline's box matches the mesh outline's box. Returns (RGB array, its mask)."""
    box = bbox(np.asarray(rgba.getchannel("A")) > 128)
    x0, y0, x1, y1 = bbox(mask)
    size = (x1 - x0, y1 - y0)
    rgb = np.array(rgba.convert("RGB").crop(box).resize(size, Image.LANCZOS))
    alpha = np.asarray(rgba.getchannel("A").crop(box).resize(size, Image.BILINEAR)) > 128
    out_rgb, out_alpha = np.zeros(mask.shape + (3,), np.uint8), np.zeros(mask.shape, bool)
    out_rgb[y0:y1, x0:x1], out_alpha[y0:y1, x0:x1] = rgb, alpha
    return out_rgb, out_alpha


def masked_blur(rgb: np.ndarray, mask: np.ndarray, sigma: float = SIGMA_PX):
    """A blur that averages only pixels inside the mask, so the background can't bleed in. Returns (image, how much mask each pixel saw)."""
    cover = cv2.GaussianBlur(mask.astype(np.float32), (0, 0), sigma)
    blurred = cv2.GaussianBlur(rgb.astype(np.float32) * mask[..., None], (0, 0), sigma)
    return blurred / np.maximum(cover[..., None], 1e-3), cover


def colour_swap(generated: Image.Image, qwen_rgb: np.ndarray, region: np.ndarray, mesh: np.ndarray, sigma: float = SIGMA_PX) -> Image.Image:
    """generated + (Qwen's broad colour - generated's broad colour), over the whole mesh in this view."""
    gen = np.array(generated.convert("RGB"))
    blur_gen, cover = masked_blur(gen, region, sigma)
    blur_qwen, _ = masked_blur(qwen_rgb, region, sigma)
    delta = (blur_qwen - blur_gen) * np.clip(cover[..., None] / 0.2, 0, 1)
    out = gen.astype(np.float32)
    out[mesh] += delta[mesh]
    return Image.fromarray(np.clip(out, 0, 255).round().astype(np.uint8))


def paint_with_colour(paint, torch, mesh, front: Image.Image, swaps: dict):
    """`swaps` maps a texture view index (see views.VIEWS) to its RGBA view. Follows Hunyuan3DPaintPipeline.__call__ with these changes:
    no light removal, and the colour step between generating and baking the six views."""
    from hy3dgen.texgen.utils.uv_warp_utils import mesh_uv_wrap

    cfg = paint.config
    with torch.no_grad():
        prompt = on_white(paint.recenter_image(front))
        mesh = mesh_uv_wrap(mesh)
        paint.render.load_mesh(mesh)
        elevs, azims, weights = cfg.candidate_camera_elevs, cfg.candidate_camera_azims, cfg.candidate_view_weights
        normals = paint.render_normal_multiview(elevs, azims, use_abs_coor=True)
        positions = paint.render_position_multiview(elevs, azims)
        camera_info = [(((a // 30) + 9) % 12) // {-20: 1, 0: 1, 20: 1, -90: 3, 90: 3}[e] + {-20: 0, 0: 12, 20: 24, -90: 36, 90: 40}[e]
                       for a, e in zip(azims, elevs)]
        generated = paint.models["multiview_model"](prompt, normals + positions, camera_info)
        generated = [v.resize((cfg.render_size, cfg.render_size)) for v in generated]
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * RIM_PX + 1, 2 * RIM_PX + 1))
        for i, rgba in swaps.items():
            mesh_px = mesh_mask(paint, elevs[i], azims[i])
            rgb, alpha = align(rgba, mesh_px)
            region = cv2.erode((alpha & mesh_px).astype(np.uint8), kernel) > 0
            generated[i] = colour_swap(generated[i], rgb, region, mesh_px)
        texture, mask = paint.bake_from_multiview(generated, elevs, azims, weights, method=cfg.merge_method)
        mask_np = (mask.squeeze(-1).cpu().numpy() * 255).astype(np.uint8)
        paint.render.set_texture(paint.texture_inpaint(texture, mask_np))
        return paint.render.save_mesh()
