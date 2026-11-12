"""Mesh checks: find the separate pieces ("shells") of a mesh, remove the unwanted ones, and check printability.

Shells work on face connectivity, so pieces that only touch at a single vertex count as separate.
Wall thickness is deliberately not checked: the slicer handles that.
"""
import io
import time

import numpy as np
import trimesh

MIN_FACE_FRAC = 0.005  # the same rule as Hunyuan's FloaterRemover: pieces under 0.5% of the faces are litter
PREVIEW_MAX_PIECES = 200   # the shell review shows the biggest pieces only; at this rule, smaller ones are litter anyway
BASE_NORMAL_MIN = 0.866    # a face counts as facing down if it is within 30 degrees of straight down
BASE_TOLERANCE_MM = 0.5    # ... and lies this close to the lowest point (or 0.5% of the height, if that is more)
BASE_MIN_FOOTPRINT = 0.05  # less contact than this share of the model's footprint gets a warning


def load_mesh(path) -> trimesh.Trimesh:
    """Load a GLB or similar as one mesh, with scene transforms applied. A single textured mesh keeps its texture."""
    loaded = trimesh.load(path)
    if not isinstance(loaded, trimesh.Scene):
        return loaded
    parts = loaded.dump()
    return parts[0] if len(parts) == 1 else trimesh.util.concatenate(parts)


def parse_mesh(data: bytes, extension: str) -> trimesh.Trimesh:
    """A GLB, OBJ or STL from another program, as one Y-up mesh. STL files are Z-up by convention, so those are turned to match."""
    ext = extension.lower().lstrip(".")
    if ext not in ("glb", "obj", "stl"):
        raise ValueError("use a GLB, OBJ or STL file")
    try:
        loaded = trimesh.load(io.BytesIO(data), file_type=ext)
    except Exception as e:
        raise ValueError(f"not a readable {ext.upper()} file: {e}") from e
    if isinstance(loaded, trimesh.Scene):
        parts = [g for g in loaded.dump() if isinstance(g, trimesh.Trimesh) and len(g.faces)]
        if not parts:
            raise ValueError("the file has no mesh in it")
        loaded = parts[0] if len(parts) == 1 else trimesh.util.concatenate(parts)
    if not isinstance(loaded, trimesh.Trimesh) or not len(loaded.faces):
        raise ValueError("the file has no mesh in it")
    mesh = trimesh.Trimesh(np.array(loaded.vertices), np.array(loaded.faces), process=False)
    if ext == "stl":
        v = mesh.vertices
        mesh.vertices = np.column_stack([v[:, 0], v[:, 2], -v[:, 1]])
    return mesh


def _plain(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """Geometry only, with vertices joined by position (texture seams would otherwise look like open edges)."""
    m = trimesh.Trimesh(np.array(mesh.vertices), np.array(mesh.faces), process=False)
    m.merge_vertices()
    return m


def _edge_counts(m: trimesh.Trimesh):
    _, counts = np.unique(m.edges_sorted, axis=0, return_counts=True)
    return int((counts == 1).sum()), int((counts > 2).sum())


def _self_intersecting_faces(m: trimesh.Trimesh) -> int:
    import pymeshlab
    ms = pymeshlab.MeshSet()
    ms.add_mesh(pymeshlab.Mesh(vertex_matrix=m.vertices, face_matrix=m.faces))
    ms.apply_filter("compute_selection_by_self_intersections_per_face")
    return int(ms.current_mesh().selected_face_number())


def _check(check_id, name, passed, detail, **values):
    return {"id": check_id, "name": name, "status": "pass" if passed else "warn", "detail": detail, **values}


def print_check(mesh: trimesh.Trimesh, height_mm: float) -> dict:
    """Printability report at the given printed height. Y is up, as in GLB. Reports only; changes nothing."""
    start = time.time()
    m = _plain(mesh)
    size = m.extents
    scale = height_mm / float(size[1])
    checks = []

    open_edges, over_shared = _edge_counts(m)
    closed = open_edges == 0 and over_shared == 0
    checks.append(_check(
        "watertight", "Watertight and manifold", closed,
        "Closed surface, and every edge joins exactly two faces." if closed else
        f"{open_edges:,} open edges (holes) and {over_shared:,} edges shared by more than two faces.",
        open_edges=open_edges, non_manifold_edges=over_shared))

    consistent = bool(m.is_winding_consistent)
    inside_out = closed and float(m.volume) < 0
    checks.append(_check(
        "normals", "Normals face outward", consistent and not inside_out,
        "Faces are consistently oriented, pointing out." if consistent and not inside_out else
        ("The surface is inside out." if inside_out else "Some faces point the wrong way."),
        winding_consistent=consistent, inside_out=inside_out))

    degenerate = int((~m.nondegenerate_faces()).sum())
    checks.append(_check("degenerate", "No degenerate faces", degenerate == 0,
                         "No zero-area triangles." if degenerate == 0 else f"{degenerate:,} zero-area triangles.",
                         count=degenerate))

    crossing = _self_intersecting_faces(m)
    checks.append(_check(
        "self_intersections", "No self-intersections", crossing == 0,
        "No surfaces pass through each other." if crossing == 0 else
        f"{crossing:,} faces pass through another part of the surface ({crossing / len(m.faces):.2%} of all faces).",
        count=crossing))

    pieces = shells(m)
    smallest = pieces[-1]
    checks.append(_check(
        "shells", "One solid piece", len(pieces) == 1,
        "The model is a single piece." if len(pieces) == 1 else
        f"{len(pieces)} separate pieces. The smallest is {smallest['frac']:.3%} of the faces. "
        "Loose pieces print as separate debris.",
        count=len(pieces)))

    y = m.triangles_center[:, 1]
    tolerance = max(BASE_TOLERANCE_MM, 0.005 * height_mm) / scale
    bottom = (m.face_normals[:, 1] <= -BASE_NORMAL_MIN) & (y - m.bounds[0][1] <= tolerance)
    base_mm2 = float(m.area_faces[bottom].sum() * scale ** 2)
    footprint_mm2 = float(size[0] * size[2] * scale ** 2)
    share = base_mm2 / footprint_mm2 if footprint_mm2 else 0.0
    checks.append(_check(
        "flat_base", "Flat base", share >= BASE_MIN_FOOTPRINT,
        f"About {base_mm2:,.0f} mm² rests on the print bed ({share:.0%} of its footprint)." if share >= BASE_MIN_FOOTPRINT
        else f"Only about {base_mm2:,.0f} mm² rests on the print bed ({share:.0%} of its footprint). "
             "It may need supports or a brim, or may tip over.",
        base_mm2=round(base_mm2, 1), footprint_share=round(share, 4)))

    return {"height_mm": height_mm,
            "size_mm": {"width": round(float(size[0] * scale), 2), "height": round(float(size[1] * scale), 2),
                        "depth": round(float(size[2] * scale), 2)},
            "faces": len(m.faces), "ok": all(c["status"] == "pass" for c in checks), "checks": checks,
            "seconds": round(time.time() - start, 2)}


def _merged(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """A copy with vertices joined across UV and normal seams, which would otherwise split a piece in two."""
    m = mesh.copy()
    m.merge_vertices(merge_tex=True, merge_norm=True)
    return m


def _labels(mesh: trimesh.Trimesh) -> np.ndarray:
    return trimesh.graph.connected_component_labels(mesh.face_adjacency, node_count=len(mesh.faces))


def _ranked(labels: np.ndarray):
    """Returns (label of each rank, face count of each rank), biggest piece first, so ids are stable."""
    found, counts = np.unique(labels, return_counts=True)
    order = np.argsort(-counts, kind="stable")
    return found[order], counts[order]


def shells(mesh: trimesh.Trimesh) -> list:
    """One entry per piece, biggest first: id, faces, frac (of all faces), area."""
    m = _merged(mesh)
    labels = _labels(m)
    found, counts = _ranked(labels)
    area = np.bincount(labels, weights=m.area_faces, minlength=int(found.max()) + 1)
    return [{"id": i, "faces": int(c), "frac": float(c / len(m.faces)), "area": float(area[f])}
            for i, (f, c) in enumerate(zip(found, counts))]


def clean(mesh: trimesh.Trimesh, min_face_frac: float = MIN_FACE_FRAC, keep_ids=None):
    """Remove small pieces, or keep exactly `keep_ids` when it is given.

    Returns (new mesh, report). The input mesh is not changed. Without `keep_ids` the largest piece always stays.
    Degenerate (zero-area) faces are removed from what remains.
    """
    m = _merged(mesh)
    labels = _labels(m)
    found, counts = _ranked(labels)
    total = len(m.faces)
    if keep_ids is not None:
        kept = np.zeros(len(found), dtype=bool)
        kept[[i for i in keep_ids if 0 <= i < len(found)]] = True
    else:
        kept = counts / total >= min_face_frac
        kept[0] = True
    pieces = [{"id": i, "faces": int(c), "frac": round(float(c / total), 6), "kept": bool(k)}
              for i, (c, k) in enumerate(zip(counts, kept))]

    m.update_faces(np.isin(labels, found[kept]))
    m.remove_unreferenced_vertices()
    m, degenerate_removed, degenerate_kept = _drop_degenerate(m)
    report = {"rule": "keep_ids" if keep_ids is not None else f"pieces under {min_face_frac:.2%} of the faces",
              "pieces_before": len(found), "pieces_kept": int(kept.sum()),
              "faces_before": total, "faces_after": len(m.faces), "degenerate_removed": degenerate_removed,
              "degenerate_kept": degenerate_kept, "pieces": pieces}
    return m, report


def shell_summary(report: dict) -> dict:
    """A clean() report without the per-piece list, for recipe.json."""
    return {k: v for k, v in report.items() if k != "pieces"}


def write_shell_preview(mesh: trimesh.Trimesh, path, limit: int = PREVIEW_MAX_PIECES) -> int:
    """A GLB for the shell review: each of the `limit` biggest pieces has its own material named piece_<id>, so the
    viewer can tell which piece was clicked and recolour it. Returns how many pieces are in the file."""
    m = _merged(mesh)
    labels = _labels(m)
    found, _ = _ranked(labels)
    scene = trimesh.Scene()
    shown = found[:limit]
    for i, f in enumerate(shown):
        piece = m.submesh([np.flatnonzero(labels == f)], append=True, repair=False)
        # a slightly different colour each, so that identical materials can't be merged when the file is written
        grey = [170 + i % 16, 170 + (i // 16) % 16, 170 + (i // 256) % 16, 255]
        piece.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(
            name=f"piece_{i}", baseColorFactor=grey, metallicFactor=0.0, roughnessFactor=0.8))
        scene.add_geometry(piece, node_name=f"piece_{i}", geom_name=f"piece_{i}")
    scene.export(path)
    return len(shown)


def _open_edges(mesh: trimesh.Trimesh) -> int:
    _, counts = np.unique(mesh.edges_sorted, axis=0, return_counts=True)
    return int((counts == 1).sum())


def _drop_degenerate(m: trimesh.Trimesh):
    """Remove zero-area faces, unless that would open a hole. A zero-area face can be what closes the surface
    (seen 2026-11-08 on the lantern's shape: removing its one such face left 3 open edges).
    Returns (mesh, faces removed, faces kept because removing them would open the mesh)."""
    good = m.nondegenerate_faces()
    count = int((~good).sum())
    if count == 0:
        return m, 0, 0
    trial = m.copy()
    trial.update_faces(good)
    trial.remove_unreferenced_vertices()
    if _open_edges(trial) > _open_edges(m):
        return m, 0, count
    return trial, count, 0
