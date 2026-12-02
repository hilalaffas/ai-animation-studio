import os
import json
import shutil
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path
from urllib.request import Request, urlopen

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

from compositor import render_video

app = FastAPI(title="AI Animation Studio Render Worker", docs_url=None, redoc_url=None)
RENDER_LOCK = threading.Semaphore(1)
MAX_IMAGE_BYTES = 25 * 1024 * 1024
MAX_AUDIO_BYTES = 50 * 1024 * 1024
MAX_OUTPUT_BYTES = 250 * 1024 * 1024
MAX_VIDEO_BYTES = 250 * 1024 * 1024
MAX_EPISODE_BYTES = 1024 * 1024 * 1024
CONTENT_EXTENSIONS = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "video/mp4": ".mp4",
}


class RenderRequest(BaseModel):
    job_id: uuid.UUID
    project_id: uuid.UUID
    manifest: dict


def _download_asset(asset_id: str, target_dir: Path) -> str:
    parsed_id = uuid.UUID(asset_id)
    api_base = os.getenv("ANIMATION_API_BASE_URL", "http://api:8000").rstrip("/")
    request = Request(f"{api_base}/api/v1/assets/{parsed_id}/download")
    try:
        with urlopen(request, timeout=45) as response:
            content_type = response.headers.get_content_type()
            if content_type.startswith("audio/"):
                max_bytes = MAX_AUDIO_BYTES
            elif content_type.startswith("video/"):
                max_bytes = MAX_VIDEO_BYTES
            else:
                max_bytes = MAX_IMAGE_BYTES
            content = response.read(max_bytes + 1)
    except Exception as exc:
        raise RuntimeError("A referenced project asset could not be downloaded.") from exc

    extension = CONTENT_EXTENSIONS.get(content_type)
    if extension is None or len(content) > max_bytes:
        raise RuntimeError("A referenced project asset has an unsupported type or size.")
    filename = f"{parsed_id}{extension}"
    (target_dir / filename).write_bytes(content)
    return filename


def _run(command: list[str], timeout_seconds: int) -> None:
    result = subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "render process failed")[-1200:]
        raise RuntimeError(f"Render command failed: {detail}")


def _cleanup_workspace(workspace: tempfile.TemporaryDirectory) -> None:
    workspace.cleanup()
    RENDER_LOCK.release()


@app.get("/health")
def health():
    return {
        "status": "ok",
        "renderer": "pillow+ffmpeg",
        "ffmpeg": bool(shutil.which("ffmpeg")),
        "ffprobe": bool(shutil.which("ffprobe")),
        "busy": RENDER_LOCK._value == 0,
    }


@app.post("/render")
def render(payload: RenderRequest):
    if not RENDER_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="The local render worker is busy.")
    workspace = tempfile.TemporaryDirectory(prefix="studio-render-")
    try:
        if not shutil.which("ffmpeg"):
            raise RuntimeError("FFmpeg must be installed in the render worker.")
        manifest = payload.manifest
        layers = manifest.get("layers")
        if not isinstance(layers, list) or not layers:
            raise RuntimeError("The animation manifest has no layers.")

        root = Path(workspace.name)
        asset_dir = root / "assets"
        asset_dir.mkdir()
        staged_manifest = dict(manifest)
        staged_layers = []
        for layer in layers:
            staged_layer = dict(layer)
            staged_layer["staged_file"] = _download_asset(
                str(layer["asset_id"]), asset_dir
            )
            staged_layers.append(staged_layer)
        staged_manifest["layers"] = staged_layers
        audio_path = None
        if manifest.get("audio_asset_id"):
            staged_manifest["audio_staged_file"] = _download_asset(
                str(manifest["audio_asset_id"]), asset_dir
            )
            audio_path = asset_dir / staged_manifest["audio_staged_file"]

        video_path = root / "scene.mp4"
        render_timeout = int(
            os.getenv("RENDER_TIMEOUT_SECONDS", os.getenv("BLENDER_SCENE_TIMEOUT_SECONDS", "600"))
        )
        render_video(
            staged_manifest,
            asset_dir,
            video_path,
            audio_path=audio_path,
            timeout_seconds=render_timeout,
            ffmpeg_timeout_seconds=int(os.getenv("FFMPEG_MUX_TIMEOUT_SECONDS", "180")),
        )

        if not video_path.is_file() or video_path.stat().st_size > MAX_OUTPUT_BYTES:
            raise RuntimeError("The MP4 output is missing or exceeds the 250 MiB limit.")
        signature = video_path.read_bytes()[:12]
        if len(signature) < 12 or signature[4:8] != b"ftyp":
            raise RuntimeError("FFmpeg did not create a valid MP4 file.")
        return FileResponse(
            video_path,
            media_type="video/mp4",
            filename=f"scene_{payload.job_id.hex[:12]}.mp4",
            background=BackgroundTask(_cleanup_workspace, workspace),
        )
    except subprocess.TimeoutExpired as exc:
        workspace.cleanup()
        RENDER_LOCK.release()
        raise HTTPException(status_code=504, detail="The render exceeded its time limit.") from exc
    except Exception as exc:
        workspace.cleanup()
        RENDER_LOCK.release()
        raise HTTPException(status_code=502, detail=str(exc)) from exc


class InspectRequest(BaseModel):
    project_id: uuid.UUID
    asset_id: uuid.UUID
    manifest: dict


class EpisodeScene(BaseModel):
    asset_id: uuid.UUID
    duration_frames: int
    width: int
    height: int
    fps: int


class AssembleRequest(BaseModel):
    project_id: uuid.UUID
    scenes: list[EpisodeScene]


@app.post("/inspect")
def inspect(payload: InspectRequest):
    if not shutil.which("ffprobe"):
        raise HTTPException(status_code=503, detail="FFprobe is not installed in the worker.")
    workspace = tempfile.TemporaryDirectory(prefix="studio-qc-")
    try:
        root = Path(workspace.name)
        asset_dir = root / "assets"
        asset_dir.mkdir()
        filename = _download_asset(str(payload.asset_id), asset_dir)
        if not filename.endswith(".mp4"):
            raise RuntimeError("QC expects an MP4 scene asset.")
        video_path = asset_dir / filename
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(video_path)],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if probe.returncode != 0:
            raise RuntimeError("FFprobe could not read the MP4 scene asset.")
        data = json.loads(probe.stdout)
        streams = data.get("streams", [])
        video = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
        audio = next((stream for stream in streams if stream.get("codec_type") == "audio"), None)
        expected_duration = int(payload.manifest["duration_frames"]) / int(payload.manifest["fps"])
        actual_duration = float((video or {}).get("duration") or data.get("format", {}).get("duration") or 0)
        tolerance = 1.0 / int(payload.manifest["fps"])
        expected_audio = bool(
            payload.manifest.get(
                "expected_audio", payload.manifest.get("audio_asset_id")
            )
        )
        checks = [
            {"name": "video_stream", "passed": video is not None, "actual": "present" if video else "missing"},
            {"name": "h264_codec", "passed": bool(video and video.get("codec_name") == "h264"), "actual": (video or {}).get("codec_name")},
            {"name": "resolution", "passed": bool(video and video.get("width") == payload.manifest["width"] and video.get("height") == payload.manifest["height"]), "actual": [video.get("width"), video.get("height")] if video else None},
            {"name": "frame_rate", "passed": bool(video and video.get("avg_frame_rate") == f"{payload.manifest['fps']}/1"), "actual": (video or {}).get("avg_frame_rate")},
            {"name": "duration", "passed": abs(actual_duration - expected_duration) <= tolerance, "expected_seconds": round(expected_duration, 3), "actual_seconds": round(actual_duration, 3)},
            {"name": "audio_presence", "passed": (audio is not None) == expected_audio, "expected": expected_audio, "actual": audio is not None},
            {"name": "file_size", "passed": 0 < video_path.stat().st_size <= MAX_OUTPUT_BYTES, "actual_bytes": video_path.stat().st_size},
        ]
        return {"passed": all(check["passed"] for check in checks), "checks": checks}
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(status_code=504, detail="QC inspection timed out.") from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        workspace.cleanup()


@app.post("/assemble")
def assemble(payload: AssembleRequest):
    if not RENDER_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="The local render worker is busy.")
    workspace = tempfile.TemporaryDirectory(prefix="studio-episode-")
    try:
        if not payload.scenes or len(payload.scenes) > 100:
            raise RuntimeError("Episode assembly requires between 1 and 100 scenes.")
        first = payload.scenes[0]
        fps = first.fps
        width = first.width
        height = first.height
        if any(scene.fps != fps for scene in payload.scenes):
            raise RuntimeError("Every episode scene must use the same frame rate.")
        duration = sum(scene.duration_frames / scene.fps for scene in payload.scenes)
        min_seconds = float(os.getenv("EPISODE_MIN_SECONDS", "1"))
        max_seconds = float(os.getenv("EPISODE_MAX_SECONDS", "3600"))
        if duration < min_seconds or duration > max_seconds:
            raise RuntimeError(
                f"Episode duration must be between {min_seconds:g} and {max_seconds:g} seconds."
            )

        root = Path(workspace.name)
        asset_dir = root / "assets"
        asset_dir.mkdir()
        inputs = []
        filters = []
        labels = []
        for index, scene in enumerate(payload.scenes):
            filename = _download_asset(str(scene.asset_id), asset_dir)
            path = asset_dir / filename
            probe_result = subprocess.run(
                ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
            if probe_result.returncode != 0:
                raise RuntimeError("An approved episode scene is not a readable video.")
            streams = json.loads(probe_result.stdout).get("streams", [])
            if not any(stream.get("codec_type") == "video" for stream in streams):
                raise RuntimeError("An approved episode scene has no video stream.")
            has_audio = any(stream.get("codec_type") == "audio" for stream in streams)
            inputs.extend(["-i", str(path)])
            scene_duration = scene.duration_frames / scene.fps
            filters.append(
                f"[{index}:v:0]trim=duration={scene_duration:.6f},setpts=PTS-STARTPTS,"
                f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black,"
                f"fps={fps},setsar=1[v{index}]"
            )
            if has_audio:
                filters.append(
                    f"[{index}:a:0]atrim=duration={scene_duration:.6f},"
                    f"asetpts=PTS-STARTPTS,apad=whole_dur={scene_duration:.6f}[a{index}]"
                )
            else:
                filters.append(
                    f"anullsrc=channel_layout=stereo:sample_rate=48000:"
                    f"d={scene_duration:.6f}[a{index}]"
                )
            labels.extend([f"[v{index}]", f"[a{index}]"])
        filters.append(
            "".join(labels)
            + f"concat=n={len(payload.scenes)}:v=1:a=1[outv][outa]"
        )
        output = root / "episode.mp4"
        command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
        command.extend(inputs)
        command.extend(
            [
                "-filter_complex", ";".join(filters),
                "-map", "[outv]", "-map", "[outa]",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
                "-movflags", "+faststart", str(output),
            ]
        )
        timeout = int(os.getenv("EPISODE_ASSEMBLY_TIMEOUT_SECONDS", "1800"))
        _run(command, timeout)
        if not output.is_file() or output.stat().st_size > MAX_EPISODE_BYTES:
            raise RuntimeError("The episode output is missing or exceeds the 1 GiB limit.")
        with output.open("rb") as rendered_file:
            signature = rendered_file.read(12)
        if len(signature) < 12 or signature[4:8] != b"ftyp":
            raise RuntimeError("FFmpeg did not create a valid MP4 episode.")
        return FileResponse(
            output,
            media_type="video/mp4",
            filename=f"episode_{payload.project_id.hex[:12]}.mp4",
            background=BackgroundTask(_cleanup_workspace, workspace),
        )
    except subprocess.TimeoutExpired as exc:
        workspace.cleanup()
        RENDER_LOCK.release()
        raise HTTPException(status_code=504, detail="Episode assembly exceeded its time limit.") from exc
    except Exception as exc:
        workspace.cleanup()
        RENDER_LOCK.release()
        raise HTTPException(status_code=502, detail=str(exc)) from exc
