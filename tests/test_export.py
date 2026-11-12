"""Printability check and STL/OBJ export. CPU only, synthetic meshes, fake engines."""
import io
import zipfile

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient
from PIL import Image

from caster import export, meshcheck
from caster.api import create_app
from conftest import wait_for


def box(extents=(1, 2, 1), at=(0, 0, 0)):
    b = trimesh.creation.box(extents=extents)
    b.apply_translation(at)
    return b


def status(report, check_id):
    return next(c for c in report["checks"] if c["id"] == check_id)["status"]


def textured_box():
    b = box()
    uv = np.random.default_rng(1).random((len(b.vertices), 2))
    material = trimesh.visual.material.PBRMaterial(baseColorTexture=Image.new("RGB", (32, 32), (200, 40, 40)))
    b.visual = trimesh.visual.TextureVisuals(uv=uv, material=material)
    return b


# ---- printability ------------------------------------------------------------------------------

def test_closed_box_passes_everything():
    report = meshcheck.print_check(box(), 100)
    assert report["ok"], report["checks"]
    assert report["size_mm"] == {"width": 50.0, "height": 100.0, "depth": 50.0}


def test_box_with_a_hole_is_flagged():
    b = box()
    b.update_faces(np.arange(len(b.faces)) != 0)
    report = meshcheck.print_check(b, 100)
    assert status(report, "watertight") == "warn"
    assert not report["ok"]


def test_inside_out_box_is_flagged():
    b = box()
    b.faces = b.faces[:, ::-1]
    assert status(meshcheck.print_check(b, 100), "normals") == "warn"


def test_overlapping_boxes_are_flagged_as_self_intersecting():
    mesh = trimesh.util.concatenate([box(), box(at=(0.5, 0.5, 0.3))])
    assert status(meshcheck.print_check(mesh, 100), "self_intersections") == "warn"


def test_separate_pieces_are_flagged():
    mesh = trimesh.util.concatenate([box(), box(extents=(0.1, 0.1, 0.1), at=(3, 0, 0))])
    report = meshcheck.print_check(mesh, 100)
    assert status(report, "shells") == "warn"
    assert status(report, "watertight") == "pass"


def test_degenerate_face_is_flagged():
    b = box()
    faces = np.vstack([b.faces, [[0, 1, 1]]])
    assert status(meshcheck.print_check(trimesh.Trimesh(b.vertices, faces, process=False), 100), "degenerate") == "warn"


def test_flat_base_on_a_box_and_none_on_a_sphere():
    report = meshcheck.print_check(box(), 100)
    assert status(report, "flat_base") == "pass"
    assert next(c for c in report["checks"] if c["id"] == "flat_base")["base_mm2"] == pytest.approx(2500, rel=0.01)
    assert status(meshcheck.print_check(trimesh.creation.icosphere(subdivisions=4), 100), "flat_base") == "warn"


def test_print_check_ignores_texture_seams():
    """A textured model has split vertices along its UV seams; those are not holes."""
    b = box()
    soup = trimesh.Trimesh(b.vertices[b.faces].reshape(-1, 3), np.arange(36).reshape(-1, 3), process=False)
    assert status(meshcheck.print_check(soup, 100), "watertight") == "pass"


# ---- export ------------------------------------------------------------------------------------

def test_stl_height_units_and_placement(tmp_path):
    path = export.write_stl(box(extents=(1, 2, 0.5), at=(7, 3, -2)), 120, tmp_path / "x.stl")
    out = trimesh.load(path)
    assert path.read_bytes()[:5] != b"solid"  # binary, not ASCII
    assert out.extents[2] == pytest.approx(120, abs=0.01)  # the model's height is along Z
    assert out.extents[0] == pytest.approx(60, abs=0.01)
    assert out.extents[1] == pytest.approx(30, abs=0.01)
    assert out.bounds[0][2] == pytest.approx(0, abs=1e-6)  # bottom on the build plate
    assert out.bounds[0][0] == pytest.approx(-out.bounds[1][0], abs=1e-6)  # centred
    assert out.bounds[0][1] == pytest.approx(-out.bounds[1][1], abs=1e-6)
    assert out.is_watertight and out.volume > 0  # rotation kept the faces pointing out


def test_stl_front_faces_minus_y():
    """A bump on the model's front (+Z in GLB) must end up on the -Y side, towards the viewer in a slicer."""
    mesh = trimesh.util.concatenate([box(), box(extents=(0.2, 0.2, 2), at=(0, 0, 1.2))])
    v = export.stl_vertices(mesh, 100)
    assert v[8:, 1].mean() < 0  # the bump's vertices come after the box's 8


def test_stl_joins_texture_seams(tmp_path):
    path = export.write_stl(textured_box(), 100, tmp_path / "x.stl")
    assert trimesh.load(path).is_watertight


def test_obj_zip_has_three_files_and_loads_with_its_texture(tmp_path):
    glb = tmp_path / "in.glb"
    textured_box().export(glb)
    path = export.write_obj_zip(meshcheck.load_mesh(glb), 80, tmp_path / "x.zip")
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        assert len(names) == 3 and "model.obj" in names and "model.mtl" in names
        z.extractall(tmp_path / "out")
    loaded = trimesh.load(tmp_path / "out" / "model.obj")
    assert loaded.extents[1] == pytest.approx(80, abs=0.01)  # Y-up
    assert loaded.bounds[0][1] == pytest.approx(0, abs=1e-3)
    assert loaded.visual.uv is not None and loaded.visual.material.image is not None


def test_no_tmp_file_left_behind(tmp_path):
    export.write_stl(box(), 100, tmp_path / "x.stl")
    assert [p.name for p in tmp_path.iterdir()] == ["x.stl"]


# ---- service and API ---------------------------------------------------------------------------

def png():
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (120, 40, 40)).save(buf, "PNG")
    return buf.getvalue()


def finished_run(svc):
    run = svc.create_from_image(png(), "My Cat.png")
    wait_for(lambda: svc.lib.read(run["id"])["state"] == "done", what="fake cast")
    return run["id"]


def test_api_printcheck_and_settings(make_service):
    svc = make_service()
    rid = finished_run(svc)
    c = TestClient(create_app(svc))
    assert c.get("/api/settings").json()["export_height_mm"] == 100.0
    report = c.get(f"/api/runs/{rid}/printcheck", params={"height_mm": 50}).json()
    assert report["size_mm"]["height"] == 50.0 and report["ok"]


def test_api_export_without_a_dialog_goes_to_the_exports_folder(make_service):
    svc = make_service()
    rid = finished_run(svc)
    c = TestClient(create_app(svc))
    r = c.post(f"/api/runs/{rid}/export", json={"format": "stl", "height_mm": 75}).json()
    assert r["name"] == "my-cat_75mm.stl" and r["saved_to"] is None and not r["cancelled"]
    assert (svc.lib.dir(rid) / "exports" / r["name"]).is_file()
    assert svc.lib.read(rid)["exports"][0]["height_mm"] == 75
    assert c.get("/api/settings").json()["export_height_mm"] == 75  # remembered


def test_export_save_as_copies_and_remembers_the_folder(make_service, tmp_path):
    svc = make_service()
    rid = finished_run(svc)
    target = tmp_path / "elsewhere"
    target.mkdir()
    seen = {}

    def dialog(name, fmt, start_dir):
        seen.update(name=name, fmt=fmt, start_dir=start_dir)
        return str(target / "chosen")  # the user typed a name with no extension

    r = svc.export(rid, "obj", 100, choose_target=dialog)
    assert seen == {"name": "my-cat_100mm_obj.zip", "fmt": "obj", "start_dir": ""}
    assert r["saved_to"] == str(target / "chosen.zip") and (target / "chosen.zip").is_file()
    assert svc.lib.settings()["export_dir"] == str(target)


def test_export_cancelled_dialog_still_keeps_the_copy_in_exports(make_service):
    svc = make_service()
    rid = finished_run(svc)
    r = svc.export(rid, "stl", 100, choose_target=lambda *a: None)
    assert r["cancelled"] and r["saved_to"] is None
    assert (svc.lib.dir(rid) / "exports" / r["name"]).is_file()


def test_repeat_export_replaces_its_record(make_service):
    svc = make_service()
    rid = finished_run(svc)
    svc.export(rid, "stl", 100)
    svc.export(rid, "stl", 100)
    svc.export(rid, "stl", 60)
    assert [e["height_mm"] for e in svc.lib.read(rid)["exports"]] == [100, 60]


@pytest.mark.parametrize("body", [{"format": "stl", "height_mm": 0}, {"format": "stl", "height_mm": 5000},
                                  {"format": "fbx", "height_mm": 100}])
def test_api_rejects_bad_export_requests(make_service, body):
    svc = make_service()
    rid = finished_run(svc)
    assert TestClient(create_app(svc)).post(f"/api/runs/{rid}/export", json=body).status_code == 400


def test_api_rejects_a_run_with_no_model(make_service):
    svc = make_service(start=False)
    run = svc.lib.new_run(source="prompt", prompt="x")
    c = TestClient(create_app(svc))
    assert c.post(f"/api/runs/{run['id']}/export", json={"format": "stl", "height_mm": 100}).status_code == 400
    assert c.get(f"/api/runs/{run['id']}/printcheck", params={"height_mm": 100}).status_code == 400
