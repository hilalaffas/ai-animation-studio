"""2D layer compositor: renders an animation manifest to an MP4 with Pillow + FFmpeg.

Why this exists
---------------
The previous renderer drove Blender in background mode just to move flat PNG planes around
with keyframes. For Kamishibai / papercut / limited-animation styles that is heavy
(~1 GB image, needs an OpenGL context even on CPU) and gives no benefit: every layer is a
flat picture. This module reproduces the same manifest contract with plain 2D affine math.

Coordinate system (documented contract of the manifest)
-------------------------------------------------------
* World units: the frame is 16 units high and ``16 * width / height`` units wide.
  Origin = frame centre, +x right, +y up.
* ``keyframe.position`` = world position of the layer's *pivot point* (``z`` only affects
  draw order, added to ``depth``; larger z is drawn on top).
* ``keyframe.rotation_degrees`` = (rx, ry, rz); only ``rz`` is used (counter-clockwise).
* ``keyframe.scale`` = (sx, sy, sz); only sx, sy are used.
* ``pivot`` = (x from left, y from bottom), both 0..1, of the layer image. (0.5, 1.0) is
  top-centre, which is the natural pivot for a hanging head or a swinging arm.
* ``parent``: child transforms are expressed in the parent's local space (relative to the
  parent's pivot) and inherit its rotation and scale, like a puppet rig.
* Interpolation between keyframes is linear; before the first / after the last keyframe the
  pose is held. ``animate_on = N`` holds every pose for N frames ("on twos/threes"), the
  classic limited-animation look.
"""

from __future__ import annotations

import math
import subprocess
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageChops

WORLD_HEIGHT_UNITS = 16.0

Matrix = tuple[float, float, float, float, float, float]  # a, b, c, d, e, f  (2x3 affine)
IDENTITY: Matrix = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)


# --------------------------------------------------------------------------- math helpers
def mul(m1: Matrix, m2: Matrix) -> Matrix:
    """Return m1 ∘ m2 (apply m2 first, then m1)."""
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + b1 * d2,
        a1 * b2 + b1 * e2,
        a1 * c2 + b1 * f2 + c1,
        d1 * a2 + e1 * d2,
        d1 * b2 + e1 * e2,
        d1 * c2 + e1 * f2 + f1,
    )


def invert(m: Matrix) -> Matrix:
    a, b, c, d, e, f = m
    det = a * e - b * d
    if abs(det) < 1e-12:
        raise ValueError("Layer transform is not invertible (zero scale).")
    ia, ib = e / det, -b / det
    id_, ie = -d / det, a / det
    return (ia, ib, -(ia * c + ib * f), id_, ie, -(id_ * c + ie * f))


def local_matrix(x: float, y: float, rotation_deg: float, sx: float, sy: float) -> Matrix:
    rad = math.radians(rotation_deg)
    cos, sin = math.cos(rad), math.sin(rad)
    # translate ∘ rotate ∘ scale
    return (cos * sx, -sin * sy, x, sin * sx, cos * sy, y)


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


# --------------------------------------------------------------------------- animation
def evaluate_pose(keyframes: list[dict], frame: int) -> tuple[float, float, float, float, float, float]:
    """Return (x, y, z, rotation_z_deg, scale_x, scale_y) at ``frame`` (linear, held at ends)."""
    ordered = sorted(keyframes, key=lambda item: item["frame"])
    if frame <= ordered[0]["frame"]:
        low = high = ordered[0]
        t = 0.0
    elif frame >= ordered[-1]["frame"]:
        low = high = ordered[-1]
        t = 0.0
    else:
        low, high, t = ordered[0], ordered[-1], 0.0
        for index in range(len(ordered) - 1):
            left, right = ordered[index], ordered[index + 1]
            if left["frame"] <= frame <= right["frame"]:
                span = right["frame"] - left["frame"]
                low, high, t = left, right, (frame - left["frame"]) / span
                break

    def pick(key: str, default: tuple[float, ...]):
        a = low.get(key, default)
        b = high.get(key, default)
        return [lerp(float(a[i]), float(b[i]), t) for i in range(len(default))]

    px, py, pz = pick("position", (0.0, 0.0, 0.0))
    _, _, rz = pick("rotation_degrees", (0.0, 0.0, 0.0))
    sx, sy, _ = pick("scale", (1.0, 1.0, 1.0))
    return px, py, pz, rz, sx, sy


def effective_frame(frame: int, animate_on: int) -> int:
    """Hold each pose for ``animate_on`` frames (limited animation)."""
    if animate_on <= 1:
        return frame
    return ((frame - 1) // animate_on) * animate_on + 1


# --------------------------------------------------------------------------- image prep
def remove_flat_background(image: Image.Image, tolerance: int = 28, softness: int = 22) -> Image.Image:
    """Make a flat, evenly coloured background transparent.

    Image generators (FLUX, Gemini) return opaque pictures. If a character was generated
    on a plain white/green/grey backdrop, sampling the four corners gives the key colour.
    This is a cheap chroma-key, not a segmentation model: it will also remove interior
    pixels that match the backdrop colour.
    """
    rgba = image.convert("RGBA")
    width, height = rgba.size
    corners = [rgba.getpixel(point)[:3] for point in ((0, 0), (width - 1, 0), (0, height - 1), (width - 1, height - 1))]
    key = tuple(sorted(channel)[len(channel) // 2] for channel in zip(*corners))
    if any(max(abs(c[i] - key[i]) for i in range(3)) > 40 for c in corners):
        return rgba  # corners disagree: not a flat backdrop, leave the image untouched
    # Per-pixel "largest channel difference" from the key colour.
    r, g, b = ImageChops.difference(rgba.convert("RGB"), Image.new("RGB", rgba.size, key)).split()
    diff = ImageChops.lighter(ImageChops.lighter(r, g), b)
    low, high = tolerance, tolerance + max(softness, 1)
    mask = diff.point(lambda v: 0 if v <= low else 255 if v >= high else int((v - low) * 255 / (high - low)))
    alpha = ImageChops.multiply(rgba.getchannel("A"), mask)
    rgba.putalpha(alpha)
    return rgba


class PreparedLayer:
    def __init__(self, spec: dict, assets_dir: Path, frame_width: int = 16, frame_height: int = 9):
        self.name: str = spec["name"]
        self.parent: str | None = spec.get("parent")
        self.depth: float = float(spec.get("depth", 0))
        self.keyframes: list[dict] = spec["keyframes"]
        self.pivot = tuple(float(v) for v in spec.get("pivot", (0.5, 0.5)))
        image = Image.open(assets_dir / spec["staged_file"])
        image.load()
        if spec.get("cutout"):
            image = remove_flat_background(image)
        self.image_width, self.image_height = image.size
        self.plane_height = float(spec.get("height_units", 3.0))
        if spec.get("cover"):
            aspect = self.image_width / max(self.image_height, 1)
            frame_units_wide = WORLD_HEIGHT_UNITS * frame_width / frame_height
            self.plane_height = max(WORLD_HEIGHT_UNITS, frame_units_wide / aspect)
        self.plane_width = self.plane_height * self.image_width / max(self.image_height, 1)
        # Premultiplied alpha avoids dark fringes when resampling transparent edges.
        self.source = image.convert("RGBa")
        # source pixel (u, v) -> layer-local world units, relative to the pivot
        pw, ph = self.plane_width, self.plane_height
        px, py = self.pivot
        self.pixel_to_local: Matrix = (
            pw / self.image_width, 0.0, -px * pw,
            0.0, -ph / self.image_height, (1.0 - py) * ph,
        )


# --------------------------------------------------------------------------- renderer
def _parse_color(value: str | None) -> tuple[int, int, int]:
    text = (value or "#000000").lstrip("#")
    if len(text) != 6:
        return (0, 0, 0)
    try:
        return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    except ValueError:
        return (0, 0, 0)


def iter_frames(manifest: dict, assets_dir: Path):
    """Yield (frame_number, Image RGB) for every frame of the scene."""
    width, height = int(manifest["width"]), int(manifest["height"])
    total = int(manifest["duration_frames"])
    animate_on = int(manifest.get("animate_on", 1) or 1)
    ppu = height / WORLD_HEIGHT_UNITS
    to_screen: Matrix = (ppu, 0.0, width / 2.0, 0.0, -ppu, height / 2.0)
    background = _parse_color(manifest.get("background_color"))

    layers = {
        spec["name"]: PreparedLayer(spec, assets_dir, width, height) for spec in manifest["layers"]
    }

    def world_matrix(layer: PreparedLayer, pose_cache: dict) -> Matrix:
        if layer.name in pose_cache:
            return pose_cache[layer.name][0]
        pose = pose_cache["_poses"][layer.name]
        local = local_matrix(pose[0], pose[1], pose[3], pose[4], pose[5])
        parent_matrix = world_matrix(layers[layer.parent], pose_cache) if layer.parent else IDENTITY
        matrix = mul(parent_matrix, local)
        pose_cache[layer.name] = (matrix,)
        return matrix

    for frame in range(1, total + 1):
        pose_frame = effective_frame(frame, animate_on)
        poses = {name: evaluate_pose(layer.keyframes, pose_frame) for name, layer in layers.items()}
        cache: dict = {"_poses": poses}
        canvas = Image.new("RGBA", (width, height), background + (255,))
        order = sorted(layers.values(), key=lambda item: item.depth + poses[item.name][2])
        for layer in order:
            full = mul(to_screen, mul(world_matrix(layer, cache), layer.pixel_to_local))
            inverse = invert(full)
            rendered = layer.source.transform(
                (width, height), Image.AFFINE, inverse, resample=Image.BILINEAR
            ).convert("RGBA")
            canvas = Image.alpha_composite(canvas, rendered)
        yield frame, canvas.convert("RGB")


def render_video(
    manifest: dict,
    assets_dir: Path,
    output_path: Path,
    *,
    audio_path: Path | None = None,
    timeout_seconds: int = 600,
    ffmpeg_timeout_seconds: int = 180,
) -> None:
    """Render ``manifest`` to ``output_path`` (H.264 MP4, optional AAC audio)."""
    width, height, fps = int(manifest["width"]), int(manifest["height"]), int(manifest["fps"])
    duration = int(manifest["duration_frames"]) / fps
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
    ]
    if audio_path is not None:
        command += ["-i", str(audio_path), "-map", "0:v:0", "-map", "1:a:0"]
    else:
        command += ["-map", "0:v:0", "-an"]
    command += [
        "-vf", "setsar=1,format=yuv420p",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-t", f"{duration:.6f}",
    ]
    if audio_path is not None:
        command += ["-af", "apad", "-c:a", "aac", "-b:a", "128k"]
    command += ["-movflags", "+faststart", str(output_path)]

    started = time.monotonic()
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=errors)

        def ffmpeg_error() -> str:
            errors.seek(0)
            return errors.read().decode(errors="replace")[-800:]

        try:
            assert process.stdin is not None
            for _, frame in iter_frames(manifest, assets_dir):
                if time.monotonic() - started > timeout_seconds:
                    raise subprocess.TimeoutExpired(command, timeout_seconds)
                process.stdin.write(frame.tobytes())
            process.stdin.close()
            process.wait(timeout=ffmpeg_timeout_seconds)
        except BrokenPipeError:
            process.wait()
            raise RuntimeError(f"FFmpeg stopped early: {ffmpeg_error()}")
        except BaseException:
            process.kill()
            process.wait()
            raise
        if process.returncode != 0:
            raise RuntimeError(f"FFmpeg failed: {ffmpeg_error()}")
