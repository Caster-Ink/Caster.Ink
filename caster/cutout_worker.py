"""One background removal in its own short-lived process (started by framing.cast_cutout).

    python -m caster.cutout_worker MODEL IN.png OUT.png

Why (measured 2026-11-13): onnxruntime keeps the memory of BiRefNet-lite's largest run and never returns it, about
7-8 GB more after every cutout. In a long-running process that piled up to 17.5 GB and made casts fail with "not
enough memory". A process that ends after one image gives all of it back.

On failure the error goes to OUT.png.err (stdout and stderr may be missing under pythonw) and the exit code is 1.
"""
import sys
import traceback
from pathlib import Path


def main(argv) -> int:
    model, src, out = argv[1], Path(argv[2]), Path(argv[3])
    try:
        from . import config
        config.ensure_streams("cutout")  # rembg's first-use download writes a progress bar to stderr
        config.setup_env()
        from PIL import Image

        from .framing import remove_background
        with Image.open(src) as img:
            img.load()
        remove_background(img, model).save(out)
        return 0
    except BaseException:
        Path(str(out) + ".err").write_text(traceback.format_exc(), encoding="utf-8")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
