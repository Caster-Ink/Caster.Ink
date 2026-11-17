"""Pack the two compiled Hunyuan3D modules, as they are installed in a working environment, into wheels.

    python installer/make_module_wheels.py SITE_PACKAGES OUT_DIR

Nothing is compiled here (the owner's choice, 2026-11-16): the installer carries exactly the binaries the casts
ran with. The files come from SITE_PACKAGES:
    custom_rasterizer\\*.py + custom_rasterizer_kernel.cp310-win_amd64.pyd   ->  custom_rasterizer-0.1-...whl
    mesh_processor.cp310-win_amd64.pyd                                       ->  mesh_processor-0.0.0-...whl
installer/README.md has the commands that compile them from the Hunyuan3D-2GP sources.
"""
import base64
import hashlib
import sys
import zipfile
from pathlib import Path

TAG = "cp310-cp310-win_amd64"


def record_line(name: str, data: bytes) -> str:
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
    return f"{name},sha256={digest},{len(data)}"


def make_wheel(out_dir: Path, name: str, version: str, files: dict, summary: str) -> Path:
    """`files` maps the path inside the wheel to the file on disk."""
    info = f"{name}-{version}.dist-info"
    parts = {arc: Path(src).read_bytes() for arc, src in sorted(files.items())}
    parts[f"{info}/METADATA"] = (f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\nSummary: {summary}\n"
                                 "Requires-Python: ==3.10.*\n").encode()
    parts[f"{info}/WHEEL"] = (f"Wheel-Version: 1.0\nGenerator: caster-installer\nRoot-Is-Purelib: false\n"
                              f"Tag: {TAG}\n").encode()
    record = [record_line(arc, data) for arc, data in parts.items()] + [f"{info}/RECORD,,"]
    parts[f"{info}/RECORD"] = ("\n".join(record) + "\n").encode()
    out = out_dir / f"{name}-{version}-{TAG}.whl"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for arc, data in parts.items():
            z.writestr(zipfile.ZipInfo(arc, date_time=(2026, 1, 1, 0, 0, 0)), data)  # fixed date: same bytes each time
    return out


def main(argv) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    site, out_dir = Path(argv[1]), Path(argv[2])
    out_dir.mkdir(parents=True, exist_ok=True)
    kernel = site / "custom_rasterizer_kernel.cp310-win_amd64.pyd"
    mesh = site / "mesh_processor.cp310-win_amd64.pyd"
    package = sorted((site / "custom_rasterizer").glob("*.py"))
    lacking = [str(p) for p in (kernel, mesh) if not p.is_file()] + ([] if package else [str(site / "custom_rasterizer")])
    if lacking:
        raise SystemExit(f"not found: {', '.join(lacking)}")
    raster = {f"custom_rasterizer/{p.name}": p for p in package}
    raster[kernel.name] = kernel
    for wheel in (
        make_wheel(out_dir, "custom_rasterizer", "0.1", raster, "Hunyuan3D-2 texture rasterizer (prebuilt)"),
        make_wheel(out_dir, "mesh_processor", "0.0.0", {mesh.name: mesh}, "Hunyuan3D-2 mesh processor (prebuilt)"),
    ):
        print(f"{wheel.name}  {wheel.stat().st_size:,} bytes  sha256 {hashlib.sha256(wheel.read_bytes()).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
