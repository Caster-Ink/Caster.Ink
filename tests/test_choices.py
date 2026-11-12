"""Create and batch switches remembered between starts (library\\settings.json). No GPU, no engines run."""
from fastapi.testclient import TestClient

from caster.api import create_app


def test_choices_are_remembered_across_a_restart(make_service, tmp_path):
    lib = tmp_path / "library"
    c = TestClient(create_app(make_service(library=lib, start=False)))
    assert "choices" not in c.get("/api/settings").json()  # nothing saved yet: the page keeps its defaults

    c.post("/api/settings/choices", json={"group": "create", "choices": {"review_cutout": True, "style": "clay"}})
    c.post("/api/settings/choices", json={"group": "create", "choices": {"strands": False}})
    c.post("/api/settings/choices", json={"group": "batch", "choices": {"two_views": True, "style": "voxel"}})

    # a new service on the same library stands in for the next start
    again = TestClient(create_app(make_service(library=lib, start=False)))
    assert again.get("/api/settings").json()["choices"] == {
        "create": {"review_cutout": True, "style": "clay", "strands": False},
        "batch": {"two_views": True, "style": "voxel"},
    }


def test_weighting_is_remembered_separately_for_create_and_batch(make_service, tmp_path):
    lib = tmp_path / "library"
    c = TestClient(create_app(make_service(library=lib, start=False)))
    c.post("/api/settings/choices", json={"group": "create", "choices": {"weighting": True}})
    c.post("/api/settings/choices", json={"group": "batch", "choices": {"weighting": False}})
    again = TestClient(create_app(make_service(library=lib, start=False)))
    assert again.get("/api/settings").json()["choices"] == {"create": {"weighting": True}, "batch": {"weighting": False}}


def test_choices_keep_the_export_settings(make_service):
    svc = make_service(start=False)
    svc.lib.update_settings(export_height_mm=75, export_dir="D:/prints")
    svc.remember_choices("create", {"relight": False})
    s = svc.settings()
    assert s["export_height_mm"] == 75 and s["export_dir"] == "D:/prints"
    assert s["choices"] == {"create": {"relight": False}}


def test_costly_switches_and_bad_values_are_refused(make_service):
    c = TestClient(create_app(make_service(start=False)))
    for group, choices in [
        ("create", {"extra_views": True}),     # about 28 min per object: starts off every time
        ("create", {"solid_windows": True}),   # vehicles only, about 5.4 min per side
        ("batch", {"auto_pick": True}),        # would skip every review stop
        ("create", {"strands": "yes"}),        # not true/false
        ("create", {"style": "no-such-style"}),
        ("elsewhere", {"strands": True}),
    ]:
        r = c.post("/api/settings/choices", json={"group": group, "choices": choices})
        assert r.status_code == 400, (group, choices)
    assert "choices" not in c.get("/api/settings").json()  # nothing was saved by the refused requests


def test_a_refused_request_saves_none_of_its_choices(make_service):
    svc = make_service(start=False)
    c = TestClient(create_app(svc))
    r = c.post("/api/settings/choices", json={"group": "create", "choices": {"strands": False, "extra_views": True}})
    assert r.status_code == 400
    assert "choices" not in svc.lib.settings()
