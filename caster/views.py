"""The extra views: which ones exist, and the ComfyUI workflows that make them with Qwen-Image-Edit 2511.

Settings come from the tests of 2026-11-09 (spike/results/qwen_flat2, relit_views, relit_colour).
Names here are Hunyuan3D-2mv's view tags. Qwen's own left and right are the other way round: its "left side view" shows the object
facing image-right, which is what 2mv calls "right" (seen by comparing with the fork's sample views). The texture step's azimuths follow 2mv.
"""

UNET = "qwen-image-edit-2511-Q4_K_M.gguf"
CLIP = "qwen_2.5_vl_7b_fp8_scaled.safetensors"
VAE = "qwen_image_vae.safetensors"
ANGLE_LORA = "qwen-image-edit-2511-multiple-angles-lora.safetensors"
LIGHTNING_LORA = "Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors"
MODEL_FILES = {"unet": [UNET], "text_encoders": [CLIP], "vae": [VAE], "loras": [ANGLE_LORA, LIGHTNING_LORA]}

# index: position in Hunyuan's texture views, whose azimuths are [0, 90, 180, 270, 0, 180]
VIEWS = {
    "back": {"label": "Back", "tag": "back", "index": 2, "prompt": "<sks> back view eye-level shot medium shot"},
    "left": {"label": "Left side", "tag": "left", "index": 1, "prompt": "<sks> right side view eye-level shot medium shot"},
    "right": {"label": "Right side", "tag": "right", "index": 3, "prompt": "<sks> left side view eye-level shot medium shot"},
}
DEFAULT_SET = ["back", "left", "right"]

RELIGHT_PROMPT = ("Relight this object with soft, even light from all sides. Remove cast shadows and bright highlights. Keep every detail, carving, "
                  "eye, marking, texture and colour exactly as they are, and keep the same object, shape, camera angle and framing on a plain white background.")
SOLID_WINDOWS_PROMPT = ("Make every window completely solid and opaque, filled with plain dark tinted glass. Nothing is visible through the glass: no interior, no seats, no light "
                        "from the other side. Keep everything else exactly the same: the same object, shape, colours, details, camera angle and framing, on a plain white background.")
SIDE_VIEWS = ("left", "right")  # where see-through glass carved real openings into the shape (tested 2026-11-10)


def _workflow(image: str, prompt: str, seed: int, prefix: str, angle_lora: bool) -> dict:
    """The sample workflow from the angle LoRA's page, in ComfyUI's API format, with a GGUF model loader."""
    model_node = ["108", 0]
    wf = {
        "41": {"class_type": "LoadImage", "inputs": {"image": image}},
        "107": {"class_type": "FluxKontextImageScale", "inputs": {"image": ["41", 0]}},
        "93": {"class_type": "CLIPLoader", "inputs": {"clip_name": CLIP, "type": "qwen_image", "device": "default"}},
        "95": {"class_type": "VAELoader", "inputs": {"vae_name": VAE}},
        "108": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": UNET}},
    }
    if angle_lora:
        wf["109"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": model_node, "lora_name": ANGLE_LORA, "strength_model": 0.9}}
        model_node = ["109", 0]
    wf.update({
        "102": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": model_node, "lora_name": LIGHTNING_LORA, "strength_model": 1}},
        "94": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["102", 0], "shift": 3.1}},
        "98": {"class_type": "CFGNorm", "inputs": {"model": ["94", 0], "strength": 1}},
        "112": {"class_type": "TextEncodeQwenImageEditPlus", "inputs": {"clip": ["93", 0], "vae": ["95", 0], "image1": ["107", 0], "prompt": prompt}},
        "100": {"class_type": "TextEncodeQwenImageEditPlus", "inputs": {"clip": ["93", 0], "vae": ["95", 0], "image1": ["107", 0], "prompt": ""}},
        "97": {"class_type": "FluxKontextMultiReferenceLatentMethod", "inputs": {"conditioning": ["112", 0], "reference_latents_method": "index_timestep_zero"}},
        "96": {"class_type": "FluxKontextMultiReferenceLatentMethod", "inputs": {"conditioning": ["100", 0], "reference_latents_method": "index_timestep_zero"}},
        "105": {"class_type": "VAEEncode", "inputs": {"pixels": ["107", 0], "vae": ["95", 0]}},
        "106": {"class_type": "KSampler", "inputs": {"model": ["98", 0], "positive": ["97", 0], "negative": ["96", 0], "latent_image": ["105", 0],
                                                     "seed": seed, "steps": 4, "cfg": 1, "sampler_name": "euler", "scheduler": "simple", "denoise": 1}},
        "103": {"class_type": "VAEDecode", "inputs": {"samples": ["106", 0], "vae": ["95", 0]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["103", 0], "filename_prefix": prefix}},
    })
    return wf


def relight_workflow(image: str, seed: int, prefix: str) -> dict:
    return _workflow(image, RELIGHT_PROMPT, seed, prefix, angle_lora=False)


def solid_windows_workflow(image: str, seed: int, prefix: str) -> dict:
    return _workflow(image, SOLID_WINDOWS_PROMPT, seed, prefix, angle_lora=False)


def view_workflow(image: str, view: str, seed: int, prefix: str) -> dict:
    return _workflow(image, VIEWS[view]["prompt"], seed, prefix, angle_lora=True)
