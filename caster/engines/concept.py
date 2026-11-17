"""Concept images: SDXL base 1.0 (fp16) + SDXL-Lightning 4-step LoRA + fp16-fix VAE, CPU offload.

Measured on the RTX 2060 6 GB (milestone 1, 2026-11-07): load 14-19 s, 8-11.5 s per 1024 px take,
peak 5,567 MiB. Settings here are the same as spike/concept_test.py.
"""
import time
from pathlib import Path

from .base import Engine

BASE = "stabilityai/stable-diffusion-xl-base-1.0"
BASE_PATTERNS = [
    "model_index.json", "scheduler/*", "tokenizer/*", "tokenizer_2/*",
    "text_encoder/config.json", "text_encoder/model.fp16.safetensors",
    "text_encoder_2/config.json", "text_encoder_2/model.fp16.safetensors",
    "unet/config.json", "unet/diffusion_pytorch_model.fp16.safetensors",
]
LIGHTNING = ("ByteDance/SDXL-Lightning", "sdxl_lightning_4step_lora.safetensors")
VAE = "madebyollin/sdxl-vae-fp16-fix"
# White-edge start (2026-11-12, spike/framing_latent_check.py "edge_50"): each take starts from the usual noise plus
# the latent of a plain white image, but only outside the centre 50 % (square), fading in over 15 % of the
# half-width. The background comes out white and the object small, without bleaching the object's colours.
# Tested on freeform: crop check 16 of 16 (plain noise 9 of 16), same speed and memory.
WHITE_EDGES = {"hole": 0.5, "feather": 0.15}
# the exact latent the test used: a plain white 1024 px image through the fp16-fix VAE (float32, on the CPU)
WHITE_LATENT = Path(__file__).with_name("white_latent_1024.npy")
STARTS = ("noise", "white_edges")
MODEL_INFO = {"base": BASE, "lora": "/".join(LIGHTNING), "vae": VAE, "steps": 4, "guidance": 0.0,
              "prompt_chunks": {"size": 75, "max": 3, "split": "comma"},
              "white_edges": {**WHITE_EDGES, "latent": WHITE_LATENT.name}}


def edge_mask(n: int, hole: float, feather: float):
    """(1, 1, n, n): 0 in the centre square (half-width `hole`, on -1..1), rising to 1 over `feather`, 1 beyond."""
    import torch
    u = torch.linspace(-1, 1, n)
    d = torch.maximum(u.abs()[None, :], u.abs()[:, None])
    return ((d - hole) / feather).clamp(0, 1)[None, None]


def start_noise(seed: int, size: int):
    """The noise StableDiffusionXLPipeline.prepare_latents draws for this seed (CPU generator, float16)."""
    import torch
    from diffusers.utils.torch_utils import randn_tensor
    return randn_tensor((1, 4, size // 8, size // 8), generator=torch.Generator("cpu").manual_seed(seed),
                        device=torch.device("cpu"), dtype=torch.float16)


def white_latent():
    import numpy as np
    import torch
    return torch.from_numpy(np.load(WHITE_LATENT, allow_pickle=False))


def white_edges_latents(seed: int, size: int, sigma_max: float, white):
    """Starting latents for a white-edge take. The pipeline multiplies them by sigma_max, which gives
    sigma_max * noise + mask * white: img2img's starting point at strength 1.0, but only where mask > 0."""
    import torch
    if size != 1024:
        raise ValueError(f"the white-edge start only has a latent for 1024 px, not {size} px")
    start = white * edge_mask(size // 8, **WHITE_EDGES) / sigma_max
    return (start_noise(seed, size).float() + start).to(torch.float16)


class ConceptEngine(Engine):
    family = "concepts"

    def __init__(self):
        super().__init__()
        self.pipe = None
        self._white = None  # white_latent(), loaded on the first white-edge run

    def load(self, ctx):
        import torch
        from diffusers import AutoencoderKL, EulerDiscreteScheduler, StableDiffusionXLPipeline
        from huggingface_hub import hf_hub_download, snapshot_download

        ctx.progress("loading concept model", None)
        # Each model at the exact revision in caster/models_manifest.json (None, the newest, if it isn't listed).
        from ..downloads import revision
        base = snapshot_download(BASE, allow_patterns=BASE_PATTERNS, revision=revision(BASE))
        vae_path = snapshot_download(VAE, allow_patterns=["config.json", "diffusion_pytorch_model.safetensors"],
                                     revision=revision(VAE))
        lora = hf_hub_download(*LIGHTNING, revision=revision(LIGHTNING[0]))
        vae = AutoencoderKL.from_pretrained(vae_path, torch_dtype=torch.float16)
        pipe = StableDiffusionXLPipeline.from_pretrained(base, vae=vae, torch_dtype=torch.float16,
                                                         variant="fp16", use_safetensors=True)
        # offline mode (HF_HUB_OFFLINE=1) needs folder + weight_name, not a bare file path
        pipe.load_lora_weights(str(Path(lora).parent), weight_name=Path(lora).name)
        pipe.fuse_lora()
        pipe.unload_lora_weights()
        pipe.scheduler = EulerDiscreteScheduler.from_config(pipe.scheduler.config, timestep_spacing="trailing")
        pipe.enable_model_cpu_offload()
        pipe.enable_vae_tiling()
        self.pipe = pipe
        self.loaded = True

    def _encode(self, text: str, weighting: bool = False):
        """The prompt as SDXL embeddings, in chunks of 75 tokens (tokens.prepare), so long prompts aren't cut at 77.

        This does what diffusers' encode_prompt does (penultimate hidden state of each encoder, joined to 2048
        wide; pooled output of encoder 2), once per chunk, then joins the chunks along the sequence. Each chunk
        is padded with its own tokenizer's pad id: tokenizer 1 pads with <|endoftext|>, tokenizer 2 with "!".
        A one-chunk prompt with no weights gives exactly what encode_prompt gives (checked by
        spike/chunk_check.py). Weighting is A1111's: scale each token, then put the chunk's mean back.
        """
        import torch
        from .. import tokens

        pipe = self.pipe
        device = pipe._execution_device
        prep = tokens.prepare(text, weighting)
        pairs = [(pipe.tokenizer, pipe.text_encoder), (pipe.tokenizer_2, pipe.text_encoder_2)]
        chunks, pooled = [], None
        with torch.no_grad():
            for ids, w in zip(prep["chunks"], prep["weights"]):
                hidden = []
                for tokenizer, encoder in pairs:
                    row = [tokenizer.bos_token_id] + ids + [tokenizer.eos_token_id]
                    row += [tokenizer.pad_token_id] * (tokenizer.model_max_length - len(row))
                    out = encoder(torch.tensor([row], device=device), output_hidden_states=True)
                    hidden.append(out.hidden_states[-2])
                    if encoder is pipe.text_encoder_2 and pooled is None:
                        pooled = out[0]  # chunk 1 only
                h = torch.cat(hidden, dim=-1)
                if any(x != 1.0 for x in w):
                    mean = h.float().mean()
                    scale = torch.ones(h.shape[1], device=device, dtype=torch.float32)
                    scale[1:1 + len(w)] = torch.tensor(w, device=device, dtype=torch.float32)
                    h = h.float() * scale[None, :, None]
                    h = h * (mean / h.mean())
                chunks.append(h)
        dtype = pipe.text_encoder_2.dtype
        return torch.cat(chunks, dim=1).to(dtype=dtype, device=device), pooled.to(dtype=dtype, device=device)

    def run(self, params, ctx):
        import torch
        from ..framing import check_framing, remove_background

        run_dir = Path(params["run_dir"])
        size = params.get("size", 1024)
        n = len(params["seeds"])
        start = params.get("start", "noise")  # runs from before 2026-11-12 have none: plain noise
        if start not in STARTS:
            raise ValueError(f"unknown concept start: {start}")
        takes, images = [], []
        prompt_embeds, pooled = self._encode(params["full_prompt"], params.get("weighting", False))
        sigma_max = None
        if start == "white_edges":
            if self._white is None:
                self._white = white_latent()
            self.pipe.scheduler.set_timesteps(4)  # init_noise_sigma depends on the step count
            sigma_max = float(self.pipe.scheduler.init_noise_sigma)
        for i, (seed, rel) in enumerate(zip(params["seeds"], params["files"]), start=1):
            ctx.check_cancel()
            ctx.progress("drawing", (i - 1) / (n + 1), f"take {i} of {n}")
            t = time.time()
            # plain noise: no latents passed, so the pipeline draws exactly as it always has
            latents = white_edges_latents(seed, size, sigma_max, self._white) if start == "white_edges" else None
            img = self.pipe(prompt_embeds=prompt_embeds, pooled_prompt_embeds=pooled, latents=latents,
                            num_inference_steps=4, guidance_scale=0.0,
                            width=size, height=size,
                            generator=torch.Generator("cpu").manual_seed(seed)).images[0]
            (run_dir / rel).parent.mkdir(parents=True, exist_ok=True)
            img.save(run_dir / rel)
            images.append(img)
            takes.append({"file": rel, "seed": seed, "seconds": round(time.time() - t, 1), "start": start})
        ctx.progress("checking framing", n / (n + 1), None)
        for take, img in zip(takes, images):
            take["framing"] = check_framing(remove_background(img))
        return {"takes": takes, "model": MODEL_INFO, "size": size}
