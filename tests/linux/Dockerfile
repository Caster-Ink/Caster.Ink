# The Linux test image: Python 3.10 and the light dependencies only (no torch, diffusers, transformers, no models).
# Built and used by tests/linux/run.ps1. The project folder is not copied in: run.ps1 mounts it read-only.
FROM python:3.10-slim

# Shared libraries that pymeshlab and opencv load (libgssapi-krb5-2 brings libcom_err, which pymeshlab asked for).
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 libgssapi-krb5-2 \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    pytest httpx pyyaml \
    pillow numpy psutil \
    fastapi uvicorn python-multipart send2trash truststore \
    opencv-python-headless trimesh pymeshlab scikit-image pygltflib xatlas

# The desktop window on Linux: pywebview with Qt (PyQt6 and its Chromium, QtWebEngine), and the shared libraries Qt
# loads. The window tests run without a screen (Qt's "offscreen" mode).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       libegl1 libxkbcommon0 libfontconfig1 libdbus-1-3 libnss3 libnspr4 libasound2 \
       libxcomposite1 libxdamage1 libxrandr2 libxtst6 libxi6 libxkbfile1 libxrender1 libxcursor1 \
       libx11-xcb1 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 \
       libxcb-shape0 libxcb-xinerama0 libxcb-xkb1 libxkbcommon-x11-0 libxshmfence1 libdrm2 libgbm1 \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir pywebview==6.2.1 PyQt6 PyQt6-WebEngine QtPy

# An ordinary user, not root: the app runs as one, and tests/test_no_local_paths.py looks for the user's name in the
# project's files (the word "root" is in many of them).
RUN useradd --create-home castertest
USER castertest

ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /src
