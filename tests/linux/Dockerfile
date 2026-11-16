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

# An ordinary user, not root: the app runs as one, and tests/test_no_local_paths.py looks for the user's name in the
# project's files (the word "root" is in many of them).
RUN useradd --create-home castertest
USER castertest

ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /src
