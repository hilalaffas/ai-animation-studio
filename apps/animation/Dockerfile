# CPU-only 2D renderer: Pillow composites the layers, FFmpeg encodes (and muxes audio).
# No Blender, no OpenGL, no GPU. Much smaller image than apt Blender.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /worker
RUN pip install --no-cache-dir "fastapi>=0.115,<1" "uvicorn[standard]>=0.30,<1" "pillow>=10.4"

COPY worker_app.py compositor.py ./
EXPOSE 8100
CMD ["uvicorn", "worker_app:app", "--host", "0.0.0.0", "--port", "8100", "--workers", "1"]
