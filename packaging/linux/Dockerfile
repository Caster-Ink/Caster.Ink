# The container packaging/linux/build.sh runs in (built and started by packaging/linux/build.ps1).
# NVIDIA's CUDA 12.4 development image for Ubuntu 22.04 (answers C3, C4): nvcc and g++ for the two Hunyuan3D
# extensions, and an Ubuntu 22.04 base, so nothing in the AppImage needs a newer system than that. No GPU is needed.
FROM nvidia/cuda:12.4.1-devel-ubuntu22.04
# "file": appimagetool needs it (it stops with "file command is missing"). The package lists are deleted again.
RUN apt-get update && apt-get install -y --no-install-recommends file && rm -rf /var/lib/apt/lists/*
# uv: the same version the Windows build uses (0.12.5), from its official image.
COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /usr/local/bin/uv
WORKDIR /work
