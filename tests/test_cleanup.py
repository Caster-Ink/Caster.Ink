"""Cutout clean-up and shell clean-up. CPU only, synthetic inputs."""
import numpy as np
import trimesh
from PIL import Image

from caster import cutout, meshcheck


def _rgba(alpha, rgb=(0, 0, 0), background=(255, 255, 255)):
    """An RGBA image whose colour is `rgb` where the object is, and `background` elsewhere."""
    arr = np.zeros(alpha.shape + (4,), dtype=np.uint8)
    arr[..., :3] = background
    arr[alpha > 0, :3] = rgb
    arr[..., 3] = alpha
    return Image.fromarray(arr, "RGBA")


def _square_alpha(size=1024, lo=300, hi=700):
    alpha = np.zeros((size, size), dtype=np.uint8)
    alpha[lo:hi, lo:hi] = 255
    return alpha


def test_soft_edge_loses_its_white_fringe():
    alpha = _square_alpha()
    alpha[290:300, 300:700] = 120  # a soft rim above the square, below the threshold
    alpha[300:310, 300:700] = 200  # a soft rim inside, above the threshold
    arr = np.array(_rgba(alpha))
    arr[300:310, 300:700, :3] = 200  # background white mixed into the black object's edge
    out, report = cutout.clean(Image.fromarray(arr, "RGBA"), remove_strands=False)
    result = np.array(out)
    assert set(np.unique(result[..., 3])) == {0, 255}
    assert result[..., :3].max() <= 3  # no pixel anywhere keeps a light colour, not even transparent ones
    assert report["soft_px"] > 0
    assert report["edge_px_decontaminated"] > 0


def test_real_edge_detail_is_kept():
    """A gold stripe along the edge of a brown object on white: gold is not 'between' brown and white."""
    brown, gold = (90, 50, 20), (230, 170, 10)
    alpha = _square_alpha()
    arr = np.array(_rgba(alpha, rgb=brown))
    arr[300:305, 300:700, :3] = gold
    result = np.array(cutout.clean(Image.fromarray(arr, "RGBA"), remove_strands=False)[0])
    r, g, b = result[302, 500, :3]
    assert r > 180 and g > 110 and b < 60  # still clearly gold, not pulled back to brown


def test_bright_object_on_bright_backdrop_is_unchanged():
    alpha = _square_alpha()
    arr = np.array(_rgba(alpha, rgb=(245, 245, 245)))
    arr[300:305, 300:700, :3] = 225  # a shaded edge on a white object
    result = np.array(cutout.clean(Image.fromarray(arr, "RGBA"), remove_strands=False)[0])
    assert tuple(result[302, 500, :3]) == (225, 225, 225)


def test_source_colours_are_used_when_given():
    alpha = _square_alpha()
    raw = _rgba(alpha, rgb=(0, 0, 0))
    source = Image.new("RGB", raw.size, (10, 200, 10))
    result = np.array(cutout.clean(raw, source=source, remove_strands=False)[0])
    assert tuple(result[500, 500, :3]) == (10, 200, 10)


def test_thin_strand_is_removed_and_thick_part_is_kept():
    alpha = _square_alpha()
    alpha[500:502, 700:900] = 255  # a 2 px whisker sticking out of the right side
    out, report = cutout.clean(_rgba(alpha))
    result = np.array(out)[..., 3]
    assert result[500, 800] == 0
    assert result[500, 500] == 255
    assert result[310, 310] == 255
    assert report["strand_px_removed"] > 0


def test_strand_removal_can_be_switched_off():
    alpha = _square_alpha()
    alpha[500:502, 700:900] = 255
    result = np.array(cutout.clean(_rgba(alpha), remove_strands=False)[0])[..., 3]
    assert result[500, 800] == 255


def test_corners_stay_sharp():
    alpha = _square_alpha()
    result = np.array(cutout.clean(_rgba(alpha))[0])[..., 3]
    assert np.count_nonzero(result) >= np.count_nonzero(alpha) * 0.999


def test_thin_object_is_left_alone():
    alpha = np.zeros((1024, 1024), dtype=np.uint8)
    alpha[100:900, 510:514] = 255  # the whole object is a 4 px wide rod
    out, report = cutout.clean(_rgba(alpha))
    assert report["strands_skipped"] is True
    assert np.array(out)[500, 512, 3] == 255


def test_small_island_is_dropped_but_large_second_part_stays():
    alpha = _square_alpha(lo=200, hi=500)
    alpha[700:900, 700:900] = 255  # a real second part
    alpha[50:60, 50:60] = 255      # a speck
    out, report = cutout.clean(_rgba(alpha))
    result = np.array(out)[..., 3]
    assert result[800, 800] == 255
    assert result[55, 55] == 0
    assert report["islands_removed"] == 1


def test_empty_image_is_returned_as_is():
    out, report = cutout.clean(_rgba(np.zeros((64, 64), dtype=np.uint8)))
    assert report["empty"] is True
    assert np.array(out)[..., 3].max() == 0


def test_input_image_is_not_changed():
    img = _rgba(_square_alpha())
    before = np.array(img).copy()
    cutout.clean(img)
    assert np.array_equal(before, np.array(img))


# ---- shells ----------------------------------------------------------------------------------

def _big_and_tiny():
    big = trimesh.creation.icosphere(subdivisions=4)  # 5,120 faces
    tiny = trimesh.creation.box(extents=(0.01, 0.01, 0.01))  # 12 faces, 0.23% of the total
    tiny.apply_translation((3, 0, 0))
    medium = trimesh.creation.icosphere(subdivisions=2, radius=0.3)  # 320 faces, about 6%
    medium.apply_translation((-3, 0, 0))
    return trimesh.util.concatenate([tiny, big, medium])


def test_shells_are_listed_biggest_first():
    found = meshcheck.shells(_big_and_tiny())
    assert [s["faces"] for s in found] == [5120, 320, 12]
    assert [s["id"] for s in found] == [0, 1, 2]
    assert abs(sum(s["frac"] for s in found) - 1) < 1e-9


def test_small_shell_is_removed_and_medium_stays():
    mesh = _big_and_tiny()
    faces_in = len(mesh.faces)
    out, report = meshcheck.clean(mesh)
    assert [s["faces"] for s in meshcheck.shells(out)] == [5120, 320]
    assert report["pieces_before"] == 3 and report["pieces_kept"] == 2
    assert [p["kept"] for p in report["pieces"]] == [True, True, False]
    assert out.is_watertight
    assert len(mesh.faces) == faces_in  # the input mesh is not changed


def test_keep_ids_is_respected():
    out, report = meshcheck.clean(_big_and_tiny(), keep_ids=[1, 2])
    assert [s["faces"] for s in meshcheck.shells(out)] == [320, 12]
    assert report["rule"] == "keep_ids"


def test_largest_piece_always_stays():
    out, report = meshcheck.clean(_big_and_tiny(), min_face_frac=0.99)
    assert [s["faces"] for s in meshcheck.shells(out)] == [5120]


def test_uv_seams_do_not_split_a_piece():
    box = trimesh.creation.box()
    soup = trimesh.Trimesh(box.vertices[box.faces].reshape(-1, 3), np.arange(36).reshape(-1, 3), process=False)
    assert len(meshcheck.shells(soup)) == 1


def test_degenerate_face_that_closes_the_surface_stays():
    a, b, c, d = (0, 0, 0), (2, 0, 0), (0, 2, 0), (0, 0, 2)
    m = (1, 0, 0)  # on the edge a-b, so the face a-m-b has zero area and is what joins the two sides of that edge
    vertices = np.array([a, b, c, d, m], dtype=float)
    faces = [[0, 4, 2], [4, 1, 2], [0, 1, 3], [0, 3, 2], [1, 2, 3], [0, 4, 1]]
    out, report = meshcheck.clean(trimesh.Trimesh(vertices, faces, process=False))
    assert report["degenerate_kept"] == 1 and report["degenerate_removed"] == 0
    assert len(trimesh.grouping.group_rows(out.edges_sorted, require_count=1)) == 0


def test_hunyuan_engine_wiring_without_models(tmp_path, monkeypatch):
    """Runs HunyuanEngine.run with stand-ins for the models, to check the new clean-up steps and files."""
    import json
    import types

    from caster.engines import base, hunyuan

    alpha = _square_alpha(size=256, lo=60, hi=200)
    monkeypatch.setattr(hunyuan, "cast_cutout", lambda img, **kw: _rgba(alpha))  # roles=, memory=: see framing.cast_cutout
    Image.new("RGB", (256, 256), "white").save(tmp_path / "take.png")
    seen = {}

    class FakeTextured:
        def export(self, path):
            trimesh.creation.box().export(path)

    engine = hunyuan.HunyuanEngine()
    engine.torch = types.SimpleNamespace(Generator=lambda: types.SimpleNamespace(manual_seed=lambda s: s))
    engine.shape = lambda image, **kw: seen.setdefault("shape_image", image)
    engine.export_to_trimesh = lambda outputs: [_big_and_tiny()]
    engine.face_reducer = lambda mesh: seen.setdefault("reduced", mesh)
    engine.texture = lambda mesh, image: (seen.setdefault("texture_mesh", mesh), FakeTextured())[1]
    ctx = base.JobContext(lambda e: None, types.SimpleNamespace(is_set=lambda: False))

    result = engine.run({"run_dir": str(tmp_path), "image": "take.png", "seed": 1}, ctx)

    for name in ("input_nobg_raw.png", "input_nobg.png", "shape.glb", "shape_clean.glb", "shells.json", "model.glb"):
        assert (tmp_path / name).is_file(), name
    assert set(np.unique(np.array(seen["shape_image"])[..., 3])) == {0, 255}
    assert [s["faces"] for s in meshcheck.shells(seen["texture_mesh"])] == [5120, 320]
    assert result["shells"]["pieces_before"] == 3 and "pieces" not in result["shells"]
    assert len(json.loads((tmp_path / "shells.json").read_text(encoding="utf-8"))["pieces"]) == 3
    assert result["cutout"]["kept_px"] > 0
    assert result["cutout"]["remover"] == "birefnet-general-lite"
    assert result["files"]["nobg_raw"] == "input_nobg_raw.png"


def test_degenerate_faces_are_removed():
    box = trimesh.creation.box()
    faces = np.vstack([box.faces, [[0, 0, 1]]])
    out, report = meshcheck.clean(trimesh.Trimesh(box.vertices, faces, process=False))
    assert report["degenerate_removed"] == 1
    assert len(out.faces) == 12
