import json
import os
import tempfile
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


MAX_RENDER_BYTES = 250 * 1024 * 1024


class AnimationWorkerError(RuntimeError):
    def __init__(self, message: str, *, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


def worker_url() -> str:
    return os.getenv("ANIMATION_WORKER_URL", "http://animation-worker:8100").rstrip("/")


def worker_available(timeout: int = 2) -> bool:
    try:
        with urlopen(f"{worker_url()}/health", timeout=timeout) as response:
            return response.status == 200
    except (OSError, ValueError):
        return False


def render_animation(job_id: str, project_id: str, manifest: dict) -> bytes:
    try:
        timeout = int(os.getenv("ANIMATION_WORKER_TIMEOUT_SECONDS", "900"))
    except ValueError as exc:
        raise AnimationWorkerError(
            "ANIMATION_WORKER_TIMEOUT_SECONDS must be an integer.", status_code=503
        ) from exc
    if timeout < 1 or timeout > 1800:
        raise AnimationWorkerError(
            "ANIMATION_WORKER_TIMEOUT_SECONDS must be between 1 and 1800.", status_code=503
        )

    body = json.dumps(
        {"job_id": job_id, "project_id": project_id, "manifest": manifest}
    ).encode("utf-8")
    request = Request(
        f"{worker_url()}/render",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            content_type = response.headers.get_content_type()
            video_bytes = response.read(MAX_RENDER_BYTES + 1)
    except HTTPError as exc:
        status = 504 if exc.code == 504 else 502
        raise AnimationWorkerError(
            "Render worker rejected or failed the job.", status_code=status
        ) from exc
    except (TimeoutError, URLError) as exc:
        timed_out = isinstance(exc, TimeoutError) or isinstance(
            getattr(exc, "reason", None), TimeoutError
        )
        message = "Animation render timed out." if timed_out else "Animation worker is unavailable."
        raise AnimationWorkerError(message, status_code=504 if timed_out else 503) from exc

    if content_type != "video/mp4" or len(video_bytes) > MAX_RENDER_BYTES:
        raise AnimationWorkerError("Animation worker returned an invalid or oversized render.")
    if len(video_bytes) < 12 or video_bytes[4:8] != b"ftyp":
        raise AnimationWorkerError("Animation worker returned an invalid MP4 file.")
    return video_bytes


def inspect_animation(project_id: str, asset_id: str, manifest: dict) -> dict:
    body = json.dumps(
        {"project_id": project_id, "asset_id": asset_id, "manifest": manifest}
    ).encode("utf-8")
    request = Request(
        f"{worker_url()}/inspect",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=45) as response:
            result = json.loads(response.read(64 * 1024).decode("utf-8"))
    except HTTPError as exc:
        raise AnimationWorkerError(
            "FFprobe could not inspect the rendered scene.",
            status_code=504 if exc.code == 504 else 502,
        ) from exc
    except (TimeoutError, URLError, json.JSONDecodeError) as exc:
        raise AnimationWorkerError(
            "Animation QC worker is unavailable or returned invalid data.",
            status_code=503,
        ) from exc
    if not isinstance(result, dict) or not isinstance(result.get("checks"), list):
        raise AnimationWorkerError("Animation QC worker returned an invalid report.")
    return result


def assemble_episode(project_id: str, scenes: list[dict]):
    body = json.dumps({"project_id": project_id, "scenes": scenes}).encode("utf-8")
    request = Request(
        f"{worker_url()}/assemble",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        timeout = int(os.getenv("EPISODE_ASSEMBLY_TIMEOUT_SECONDS", "1800"))
    except ValueError as exc:
        raise AnimationWorkerError(
            "EPISODE_ASSEMBLY_TIMEOUT_SECONDS must be an integer.", status_code=503
        ) from exc
    if timeout < 1 or timeout > 3600:
        raise AnimationWorkerError(
            "EPISODE_ASSEMBLY_TIMEOUT_SECONDS must be between 1 and 3600.",
            status_code=503,
        )

    try:
        spool = tempfile.SpooledTemporaryFile(max_size=16 * 1024 * 1024)
        with urlopen(request, timeout=timeout) as response:
            if response.headers.get_content_type() != "video/mp4":
                raise AnimationWorkerError("Episode worker returned an invalid content type.")
            total_bytes = 0
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > 1024 * 1024 * 1024:
                    raise AnimationWorkerError("Episode output exceeds the 1 GiB limit.")
                spool.write(chunk)
        spool.seek(0)
        signature = spool.read(12)
        spool.seek(0)
        if len(signature) < 12 or signature[4:8] != b"ftyp":
            spool.close()
            raise AnimationWorkerError("Episode worker returned an invalid MP4 file.")
        return spool, total_bytes
    except HTTPError as exc:
        status = 504 if exc.code == 504 else 502
        raise AnimationWorkerError(
            "FFmpeg could not assemble the approved scenes into an episode.",
            status_code=status,
        ) from exc
    except (TimeoutError, URLError) as exc:
        timed_out = isinstance(exc, TimeoutError) or isinstance(
            getattr(exc, "reason", None), TimeoutError
        )
        message = "Episode assembly timed out." if timed_out else "Animation worker is unavailable."
        raise AnimationWorkerError(message, status_code=504 if timed_out else 503) from exc
