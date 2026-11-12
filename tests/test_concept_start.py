"""The white-edge start for concept takes (engines/concept.py). CPU only: no model is loaded."""
from pathlib import Path

import numpy as np
import pytest
import torch

from caster.engines import concept

SPIKE_LATENT = Path(__file__).resolve().parents[1] / "spike" / "results" / "white_latent_1024.pt"


def test_edge_mask_is_clear_in_the_middle_and_white_at_the_edges():
    m = concept.edge_mask(128, **concept.WHITE_EDGES)
    assert m.shape == (1, 1, 128, 128) and m.dtype == torch.float32
    assert m[0, 0, 64, 64] == 0 and m[0, 0, 0, 0] == 1 and m[0, 0, 0, 64] == 1 and m[0, 0, 64, 127] == 1
    assert m.min() == 0 and m.max() == 1
    row = m[0, 0, 64]
    u = torch.linspace(-1, 1, 128)
    assert torch.all(row[u.abs() <= 0.5] == 0)                 # the centre 50 %
    assert torch.all(row[u.abs() >= 0.65] == 1)                # past the 15 % feather
    ramp = row[(u.abs() > 0.5) & (u.abs() < 0.65)]
    assert torch.all((ramp > 0) & (ramp < 1))


def test_edge_mask_matches_the_tested_one():
    # the same maths as mask("edge_50") in spike/framing_latent_check.py, written out again
    u = torch.linspace(-1, 1, 128)
    d = torch.maximum(u.abs()[None, :], u.abs()[:, None])
    tested = ((d - 0.5) / 0.15).clamp(0, 1)[None, None]
    assert torch.equal(concept.edge_mask(128, 0.5, 0.15), tested)


def test_start_noise_is_what_the_pipeline_draws():
    a = concept.start_noise(1000, 1024)
    expected = torch.randn((1, 4, 128, 128), generator=torch.Generator("cpu").manual_seed(1000), dtype=torch.float16)
    assert a.dtype == torch.float16 and torch.equal(a, expected)
    assert not torch.equal(a, concept.start_noise(1001, 1024))


def test_white_latent_file_loads_without_pickle():
    w = concept.white_latent()
    assert w.shape == (1, 4, 128, 128) and w.dtype == torch.float32
    np.load(concept.WHITE_LATENT, allow_pickle=False)  # raises if the file needed pickle
    inner = w[:, :, 4:-4, 4:-4]
    assert torch.allclose(inner.mean(dim=(0, 2, 3)), torch.tensor([2.3362, 0.2193, 1.2682, -1.0461]), atol=1e-3)


@pytest.mark.skipif(not SPIKE_LATENT.exists(), reason="the spike's tensor isn't on this machine")
def test_white_latent_is_exactly_the_tested_one():
    assert torch.equal(concept.white_latent(), torch.load(SPIKE_LATENT, weights_only=True))


def test_white_edges_latents_add_white_only_outside_the_middle():
    white = concept.white_latent()
    lat = concept.white_edges_latents(1000, 1024, 14.615, white)
    noise = concept.start_noise(1000, 1024)
    assert lat.dtype == torch.float16 and lat.shape == noise.shape
    assert torch.equal(lat[:, :, 64, 64], noise[:, :, 64, 64])  # centre: plain noise
    corner = (noise[:, :, 0, 0].float() + white[:, :, 0, 0] / 14.615).to(torch.float16)
    assert torch.equal(lat[:, :, 0, 0], corner)


def test_white_edges_only_at_1024():
    with pytest.raises(ValueError, match="1024"):
        concept.white_edges_latents(1000, 768, 14.615, concept.white_latent())


def test_unknown_start_is_refused():
    eng = concept.ConceptEngine()
    with pytest.raises(ValueError, match="unknown concept start"):
        eng.run({"run_dir": ".", "full_prompt": "x", "seeds": [1], "files": ["a.png"], "start": "grey"}, None)
