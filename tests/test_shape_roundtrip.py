"""The Blender round trip: export a shape, import an edited one, texture only. Fake engines, CPU only."""
import io
import json

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient
from PIL import Image

from caster import export, meshcheck
from caster.api import create_app
from conftest import wait_for


def png():
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (120, 40, 40)).save(buf, "PNG")
    return buf.getvalue()


def state(svc, rid):
    return svc.lib.read(rid)["state"]


def until(svc, rid, wanted):
    wait_for(lambda: state(svc, rid) == wanted, what=f"state {wanted}, last {state(svc, rid)}")


def finished(svc, **options):
    rid = svc.create_from_image(png(), "My Thing.png", options=options)["id"]
    until(svc, rid, "done")
    return rid


def edited_glb():
    return trimesh.creation.box(extents=(1, 2, 3)).export(file_type="glb")


def test_shape_export_glb_is_the_cleaned_shape(make_service):
    svc = make_service()
    rid = finished(svc)
    r = svc.shape_export(rid, "glb")
    assert r["name"] == "my-thing_shape.glb" and r["saved_to"] is None
    exported = meshcheck.load_mesh(svc.lib.dir(rid) / "exports" / r["name"])
    assert len(meshcheck.shells(exported)) == 1


def test_shape_export_obj_loads_back(make_service):
    svc = make_service()
    rid = finished(svc)
    r = svc.shape_export(rid, "shape_obj")
    mesh = trimesh.load(svc.lib.dir(rid) / "exports" / r["name"])
    assert r["name"].endswith(".obj") and len(mesh.faces) > 0


def test_shape_export_save_as_and_cancel(make_service, tmp_path):
    svc = make_service()
    rid = finished(svc)
    r = svc.shape_export(rid, "glb", choose_target=lambda name, fmt, start: str(tmp_path / "mine"))
    assert r["saved_to"] == str(tmp_path / "mine.glb") and (tmp_path / "mine.glb").is_file()
    r = svc.shape_export(rid, "glb", choose_target=lambda *a: None)
    assert r["cancelled"]


def test_shape_export_rejects_bad_requests(make_service):
    svc = make_service()
    rid = finished(svc)
    with pytest.raises(ValueError, match="unknown shape format"):
        svc.shape_export(rid, "fbx")
    empty = svc.lib.new_run(source="prompt", prompt="x")
    with pytest.raises(ValueError, match="no shape"):
        svc.shape_export(empty["id"], "glb")


def test_import_makes_a_linked_entry_and_textures_only(make_service):
    svc = make_service()
    rid = finished(svc)
    before = (svc.lib.dir(rid) / "model.glb").read_bytes()
    new = svc.import_shape(rid, edited_glb(), "edited.glb")["id"]
    until(svc, new, "done")
    r = svc.lib.read(new)
    assert r["source"] == "edited" and r["parent"] == rid and r["imported_from"] == "edited.glb"
    assert [(j["kind"], j["params"]["step"]) for j in svc.run(new)["jobs"]] == [("cast", "texture")]
    assert r["cast"]["seed"] == svc.lib.read(rid)["cast"]["seed"] and r["cast"]["image"] == r["input"]
    for key in ("shape", "shape_clean", "nobg", "shells", "model", "thumb"):
        assert (svc.lib.dir(new) / r["files"][key]).is_file(), key
    assert meshcheck.load_mesh(svc.lib.dir(new) / "model.glb").extents == pytest.approx([1, 2, 3], abs=1e-3)
    assert (svc.lib.dir(rid) / "model.glb").read_bytes() == before  # the original is untouched


def test_import_keeps_small_pieces(make_service):
    svc = make_service()
    rid = finished(svc)
    parts = [trimesh.creation.icosphere(subdivisions=4), trimesh.creation.box(extents=(0.01, 0.01, 0.01))]
    parts[1].apply_translation((3, 0, 0))
    new = svc.import_shape(rid, trimesh.util.concatenate(parts).export(file_type="glb"), "edited.glb")["id"]
    until(svc, new, "done")
    report = json.loads((svc.lib.dir(new) / "shells.json").read_text(encoding="utf-8"))
    assert report["pieces_before"] == 2 and report["pieces_kept"] == 2


def test_import_after_extra_views_paints_from_the_views(make_service):
    svc = make_service()
    rid = finished(svc, extra_views=True, review_views=False)
    new = svc.import_shape(rid, edited_glb(), "edited.glb")["id"]
    until(svc, new, "done")
    job = svc.run(new)["jobs"][-1]
    assert job["kind"] == "cast_mv" and set(job["params"]["colour_views"]) == {"back", "left", "right"}
    assert (svc.lib.dir(new) / "views" / "back_nobg.png").is_file()


def test_stl_is_turned_back_to_y_up(make_service, tmp_path):
    """Caster's own Z-up STL, read back, must stand the same way as the model it came from."""
    mesh = trimesh.creation.box(extents=(1, 2, 0.5))
    path = export.write_stl(mesh, 200, tmp_path / "x.stl")
    parsed = meshcheck.parse_mesh(path.read_bytes(), ".stl")
    assert parsed.extents == pytest.approx([100, 200, 50], abs=0.01)  # the tallest side is Y again


def test_stl_front_stays_the_front(tmp_path):
    bump = trimesh.creation.box(extents=(0.2, 0.2, 2))
    bump.apply_translation((0, 0, 1.2))  # sticks out of the front, +Z
    mesh = trimesh.util.concatenate([trimesh.creation.box(), bump])
    parsed = meshcheck.parse_mesh(export.write_stl(mesh, 100, tmp_path / "x.stl").read_bytes(), ".stl")
    v = np.array(parsed.vertices)
    assert abs(v[:, 2].max() - v[:, 2].mean()) > abs(v[:, 2].min() - v[:, 2].mean())


@pytest.mark.parametrize("ext", ["glb", "obj"])
def test_parse_keeps_the_axes(ext):
    mesh = trimesh.creation.box(extents=(1, 2, 3))
    parsed = meshcheck.parse_mesh(mesh.export(file_type=ext).encode() if ext == "obj" else mesh.export(file_type=ext), ext)
    assert parsed.extents == pytest.approx([1, 2, 3], abs=1e-3)


def test_import_rejects_bad_files(make_service):
    svc = make_service()
    rid = finished(svc)
    with pytest.raises(ValueError, match="GLB, OBJ or STL"):
        svc.import_shape(rid, b"x", "edited.fbx")
    with pytest.raises(ValueError):
        svc.import_shape(rid, b"not a mesh", "edited.glb")
    assert len(svc.lib.list()) == 1  # nothing was left behind


def test_import_needs_a_cutout(make_service):
    svc = make_service(start=False)
    r = svc.lib.new_run(source="prompt", prompt="x")
    with pytest.raises(ValueError, match="no cutout"):
        svc.import_shape(r["id"], edited_glb(), "edited.glb")


def test_api_round_trip(make_service):
    svc = make_service()
    rid = finished(svc)
    c = TestClient(create_app(svc))
    assert c.post(f"/api/runs/{rid}/shape-export", json={"format": "glb"}).json()["name"].endswith("_shape.glb")
    assert c.post(f"/api/runs/{rid}/shape-export", json={"format": "x"}).status_code == 400
    new = c.post(f"/api/runs/{rid}/shape-import", files={"file": ("e.glb", edited_glb(), "model/gltf-binary")}).json()["id"]
    until(svc, new, "done")
    assert c.post(f"/api/runs/{rid}/shape-import", files={"file": ("e.txt", b"x", "text/plain")}).status_code == 400
