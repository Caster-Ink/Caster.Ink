#!/bin/sh
# Builds the Caster.Ink AppImage. Runs inside the container from packaging/linux/Dockerfile; started by
# packaging/linux/build.ps1, which mounts:
#   /stage      read-only: app/ (the files git tracks, as installer/build.ps1 collects them, plus VERSION)
#   /recipe     read-only: this folder (AppRun, caster-ink.desktop, requirements-linux.lock, ...)
#   /downloads  read-only: appimagetool and the AppImage runtime (pinned releases, checked below)
#   /dist       the result: Caster.Ink-<version>-x86_64.AppImage
#   /root/.cache/uv   the package cache volume (caster-appimage-uv-cache)
#
#   sh /recipe/build.sh <version>
set -eu
VERSION="$1"
APPDIR=/work/Caster.Ink.AppDir
OUT="/dist/Caster.Ink-$VERSION-x86_64.AppImage"
export UV_PYTHON_INSTALL_DIR=/root/.cache/uv/python-installs
# The two compiled extensions (step 2, 2026-11-17): RTX 20 to 40 (the user's choice); required, because with no
# GPU visible torch 2.5 builds an empty list and stops. Two compiler processes at a time, to keep memory down.
export TORCH_CUDA_ARCH_LIST="7.5;8.0;8.6;8.9"
export MAX_JOBS=2
log() { printf '\n=== %s  (%s)\n' "$*" "$(date +%H:%M:%S)"; }

log "the downloaded tools are the pinned releases"
cat > /work/tools.sha256 <<'EOF'
ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0  /downloads/appimagetool-x86_64.AppImage
2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d  /downloads/runtime-x86_64
EOF
sha256sum -c /work/tools.sha256

log "Python 3.10.21 (uv-managed, the Windows build's version), copied into the AppImage folder"
rm -rf "$APPDIR" /work/build /work/wheels
mkdir -p "$APPDIR" /work/build /work/wheels
uv python install 3.10.21
PYBIN="$(uv python find 3.10.21)"
cp -a "$(dirname "$(dirname "$(readlink -f "$PYBIN")")")" "$APPDIR/python"
PY="$APPDIR/python/bin/python3"
"$PY" -c "import sys; print(sys.version)"

log "packages: packaging/linux/requirements-linux.lock (the Windows versions), exactly as listed"
uv pip install --python "$PY" --break-system-packages --no-deps --require-hashes -q \
    --index-strategy unsafe-best-match -r /recipe/requirements-linux.lock
"$PY" -c "import torch; print('torch', torch.__version__)"

log "the two Hunyuan3D extensions (compiled here; the submodule copy in /stage is not written)"
cp -r /stage/app/vendor/Hunyuan3D-2GP/hy3dgen/texgen/custom_rasterizer \
      /stage/app/vendor/Hunyuan3D-2GP/hy3dgen/texgen/differentiable_renderer /work/build/
(cd /work/build/custom_rasterizer && "$PY" setup.py bdist_wheel -d /work/wheels > /work/custom_rasterizer.log 2>&1) \
    || { tail -n 40 /work/custom_rasterizer.log; echo "COMPILE FAILED: custom_rasterizer"; exit 10; }
(cd /work/build/differentiable_renderer && "$PY" setup.py bdist_wheel -d /work/wheels > /work/mesh_processor.log 2>&1) \
    || { tail -n 40 /work/mesh_processor.log; echo "COMPILE FAILED: mesh_processor"; exit 11; }
uv pip install --python "$PY" --break-system-packages --no-deps -q /work/wheels/*.whl
"$PY" -c "import torch, custom_rasterizer_kernel, mesh_processor, custom_rasterizer; print('extensions import')"

log "the app, the start script, the desktop entry and the icon"
cp -a /stage/app "$APPDIR/app"
cp /recipe/AppRun "$APPDIR/AppRun"
chmod 755 "$APPDIR/AppRun"
cp /recipe/caster-ink.desktop "$APPDIR/caster-ink.desktop"
cp "$APPDIR/app/branding/logo/caster.png" "$APPDIR/caster-ink.png"
ln -s caster-ink.png "$APPDIR/.DirIcon"
cat "$APPDIR/app/VERSION"

log "precompile the Python files (the AppImage is read-only, so Python can't save them when it runs)"
# A few files in some packages are not valid Python 3.10 (examples, templates): compileall reports them and goes on.
"$PY" -m compileall -q -j 2 "$APPDIR/app" "$APPDIR/python/lib" > /work/compileall.log 2>&1 \
    || echo "compileall: $(grep -c 'Error' /work/compileall.log || true) files it could not compile (see the log)"

log "size of the AppImage folder"
du -sh "$APPDIR"
du -sh "$APPDIR/python/lib/python3.10/site-packages/nvidia" "$APPDIR/python/lib/python3.10/site-packages/torch" \
       "$APPDIR/python/lib/python3.10/site-packages/PyQt6" 2>/dev/null || true

log "appimagetool: folder -> $OUT"
rm -rf /work/appimagetool
mkdir -p /work/appimagetool
(cd /work/appimagetool && /downloads/appimagetool-x86_64.AppImage --appimage-extract > /dev/null)
ARCH=x86_64 /work/appimagetool/squashfs-root/AppRun --no-appstream --runtime-file /downloads/runtime-x86_64 \
    "$APPDIR" "$OUT"
ls -la "$OUT"
sha256sum "$OUT"
log "done"
