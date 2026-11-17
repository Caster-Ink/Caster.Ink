# A plain Ubuntu 22.04 with the libraries a normal Ubuntu desktop already has for Qt and OpenGL (the same list
# tests/linux/Dockerfile needed for the window, plus libgl1 and libglib2.0-0). No Python, no CUDA toolkit, no
# compilers: everything else has to come from the AppImage. Used by packaging/linux/test/run.ps1.
FROM ubuntu:22.04
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
       libgl1 libglib2.0-0 \
       libegl1 libxkbcommon0 libfontconfig1 libdbus-1-3 libnss3 libnspr4 libasound2 \
       libxcomposite1 libxdamage1 libxrandr2 libxtst6 libxi6 libxkbfile1 libxrender1 libxcursor1 \
       libx11-xcb1 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 \
       libxcb-shape0 libxcb-xinerama0 libxcb-xkb1 libxkbcommon-x11-0 libxshmfence1 libdrm2 libgbm1 \
    && rm -rf /var/lib/apt/lists/*
# An ordinary user with an empty home folder: the check looks at everything the app writes there.
RUN useradd --create-home caster && mkdir /opt/appimage && chown caster /opt/appimage
USER caster
WORKDIR /home/caster
