"""Write a model as STL or zipped OBJ for 3D printing, in millimetres. Models are Y-up, as in GLB."""
import os
import zipfile
from pathlib import Path

import numpy as np
import trimesh
from trimesh.exchange.obj import export_obj

MIN_HEIGHT_MM = 1.0
MAX_HEIGHT_MM = 2000.0
DEFAULT_HEIGHT_MM = 100.0
FORMATS = {"stl": ".stl", "obj": ".zip"}
DIALOG_FILTER = {"stl": "STL file (*.stl)", "obj": "Zipped OBJ (*.zip)", "glb": "GLB file (*.glb)", "shape_obj": "OBJ file (*.obj)"}


def check_height(height_mm: float) -> float:
    height_mm = float(height_mm)
    if not MIN_HEIGHT_MM <= height_mm <= MAX_HEIGHT_MM:
        raise ValueError(f"height must be between {MIN_HEIGHT_MM:g} and {MAX_HEIGHT_MM:g} mm")
    return height_mm


def _scale(mesh: trimesh.Trimesh, height_mm: float) -> float:
    extent = float(mesh.extents[1])
    if extent <= 0:
        raise ValueError("the model has no height")
    return height_mm / extent


def stl_vertices(mesh: trimesh.Trimesh, height_mm: float) -> np.ndarray:
    """Millimetres, Z-up (slicers expect that), bottom on the build plate at Z = 0, centred in X and Y.
    A rotation, not an axis swap, so faces keep their orientation. The model's front ends up facing -Y."""
    v = np.array(mesh.vertices, dtype=np.float64) * _scale(mesh, height_mm)
    v = np.column_stack([v[:, 0], -v[:, 2], v[:, 1]])
    low, high = v.min(0), v.max(0)
    return v - [(low[0] + high[0]) / 2, (low[1] + high[1]) / 2, low[2]]


def write_stl(mesh: trimesh.Trimesh, height_mm: float, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    solid = trimesh.Trimesh(stl_vertices(mesh, height_mm), np.array(mesh.faces), process=False)
    solid.merge_vertices()  # texture seams are not edges of the solid
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(solid.export(file_type="stl"))
    os.replace(tmp, path)
    return path


def write_obj_zip(mesh: trimesh.Trimesh, height_mm: float, path: Path) -> Path:
    """OBJ + MTL + texture in one zip, so they can't get separated. Same scale as the STL; Y-up, the OBJ convention;
    bottom at Y = 0, centred in X and Z."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    m = mesh.copy()
    v = np.array(m.vertices, dtype=np.float64) * _scale(mesh, height_mm)
    low, high = v.min(0), v.max(0)
    m.vertices = v - [(low[0] + high[0]) / 2, low[1], (low[2] + high[2]) / 2]
    has_uv = getattr(m.visual, "uv", None) is not None
    text, extras = export_obj(m, include_texture=has_uv, return_texture=True, mtl_name="model.mtl", digits=4)
    tmp = path.with_name(path.name + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("model.obj", text)
        for name, data in extras.items():
            z.writestr(name, data)
    os.replace(tmp, path)
    return path


def write(fmt: str, mesh: trimesh.Trimesh, height_mm: float, path: Path) -> Path:
    if fmt == "stl":
        return write_stl(mesh, height_mm, path)
    if fmt == "obj":
        return write_obj_zip(mesh, height_mm, path)
    raise ValueError(f"unknown export format: {fmt}")
