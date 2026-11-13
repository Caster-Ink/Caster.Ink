"""docs/roadmap.yaml stays well-formed: known phases in order, known areas and statuses, required fields, unique ids,
and references (depends_on, links) that point at items that exist."""
from pathlib import Path

import yaml

ROADMAP = Path(__file__).resolve().parents[1] / "docs" / "roadmap.yaml"
PHASES = ["now", "before-launch", "launch", "after-launch", "parked", "done"]
STATUSES = {"open", "in-progress", "waiting", "done"}
REQUIRED = {"id", "title", "area", "status"}
OPTIONAL = {"needs", "depends_on", "after", "source", "notes", "open_questions", "done", "links"}
LISTS = ("needs", "depends_on", "links", "open_questions")


def load():
    return yaml.safe_load(ROADMAP.read_text(encoding="utf-8"))


def items(data):
    for phase in data["phases"]:
        for item in phase.get("items") or []:
            yield phase["id"], item


def test_top_level_and_phases():
    data = load()
    assert set(data) == {"updated", "areas", "phases"}
    assert [p["id"] for p in data["phases"]] == PHASES
    assert all(p.get("name") for p in data["phases"])


def test_items_have_known_fields_and_values():
    data = load()
    areas = set(data["areas"])
    problems = []
    for phase, item in items(data):
        name = item.get("id", "<no id>")
        missing = REQUIRED - set(item)
        unknown = set(item) - REQUIRED - OPTIONAL
        if missing:
            problems.append(f"{name}: missing {sorted(missing)}")
        if unknown:
            problems.append(f"{name}: unknown fields {sorted(unknown)}")
        if item.get("area") not in areas:
            problems.append(f"{name}: unknown area {item.get('area')!r}")
        if item.get("status") not in STATUSES:
            problems.append(f"{name}: unknown status {item.get('status')!r}")
        if (phase == "done") != (item.get("status") == "done"):
            problems.append(f"{name}: status 'done' and the Done phase must go together")
        for key in LISTS:
            if key in item and not (isinstance(item[key], list) and all(isinstance(v, str) for v in item[key])):
                problems.append(f"{name}: {key} must be a list of text")
    assert not problems, problems


def test_ids_are_unique_and_references_exist():
    data = load()
    ids = [item["id"] for _, item in items(data)]
    assert len(ids) == len(set(ids)), sorted({i for i in ids if ids.count(i) > 1})
    known = set(ids)
    dangling = [(item["id"], ref) for _, item in items(data)
                for ref in (item.get("depends_on") or []) + (item.get("links") or []) if ref not in known]
    assert not dangling, dangling
