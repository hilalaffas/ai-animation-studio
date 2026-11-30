import json
import mimetypes
import os
import uuid
from pathlib import PurePosixPath
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen


class ComfyUIError(Exception):
    def __init__(self, message: str, *, status_code: int = 503):
        super().__init__(message)
        self.status_code = status_code


def _base_url() -> str:
    value = os.getenv("COMFYUI_BASE_URL", "").strip().rstrip("/")
    if not value:
        raise ComfyUIError("ComfyUI worker is not configured.", status_code=503)
    try:
        parsed = urlsplit(value)
    except ValueError as exc:
        raise ComfyUIError("COMFYUI_BASE_URL is invalid.", status_code=503) from exc
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ComfyUIError("COMFYUI_BASE_URL must use http:// or https://.", status_code=503)
    return value


def _request(path: str, *, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    api_token = os.getenv("COMFYUI_API_TOKEN", "").strip()
    if api_token:
        headers["Authorization"] = f"Bearer {api_token}"
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = Request(f"{_base_url()}{path}", data=body, headers=headers)

    try:
        with urlopen(request, timeout=5) as response:
            result = json.loads(response.read())
    except HTTPError as exc:
        detail = "ComfyUI rejected the request."
        try:
            error_body = json.loads(exc.read())
            if "node_errors" in error_body:
                detail = json.dumps(error_body["node_errors"], ensure_ascii=False)
        except (ValueError, OSError):
            pass
        raise ComfyUIError(detail, status_code=422 if exc.code == 400 else 502) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise ComfyUIError("ComfyUI worker is unavailable.") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ComfyUIError("ComfyUI returned an invalid JSON response.", status_code=502) from exc

    if not isinstance(result, dict):
        raise ComfyUIError("ComfyUI returned an unexpected response.", status_code=502)
    return result


def check_connection() -> dict[str, Any]:
    stats = _request("/system_stats")
    system = stats.get("system", {})
    devices = stats.get("devices", [])
    if not isinstance(system, dict) or not isinstance(devices, list):
        raise ComfyUIError("ComfyUI returned unexpected system information.", status_code=502)
    return {
        "status": "connected",
        "version": system.get("comfyui_version"),
        "device_count": len(devices),
    }


def queue_workflow(workflow: dict[str, Any]) -> dict[str, Any]:
    result = _request("/prompt", payload={"prompt": workflow})
    prompt_id = result.get("prompt_id")
    if not isinstance(prompt_id, str) or not prompt_id:
        raise ComfyUIError("ComfyUI did not return a prompt_id.", status_code=502)
    return {"prompt_id": prompt_id, "number": result.get("number")}


def get_job(prompt_id: str) -> dict[str, Any]:
    try:
        normalized_id = str(uuid.UUID(prompt_id))
    except ValueError as exc:
        raise ComfyUIError("prompt_id must be a UUID.", status_code=422) from exc
    result = _request(f"/history/{quote(normalized_id, safe='')}")
    job = result.get(normalized_id)
    if job is None:
        queue = _request("/queue")
        for queue_key, status in (("queue_running", "running"), ("queue_pending", "queued")):
            entries = queue.get(queue_key, [])
            if isinstance(entries, list) and any(
                isinstance(entry, list) and len(entry) > 1 and entry[1] == normalized_id
                for entry in entries
            ):
                return {
                    "prompt_id": normalized_id,
                    "status": status,
                    "completed": False,
                    "outputs": {},
                }
        raise ComfyUIError("ComfyUI job was not found.", status_code=404)
    if not isinstance(job, dict):
        raise ComfyUIError("ComfyUI returned an unexpected job record.", status_code=502)
    status = job.get("status", {})
    if not isinstance(status, dict):
        status = {}
    outputs = job.get("outputs", {})
    if not isinstance(outputs, dict):
        outputs = {}
    return {
        "prompt_id": normalized_id,
        "status": status.get("status_str", "unknown"),
        "completed": bool(status.get("completed", False)),
        "outputs": outputs,
    }


def download_job_image(
    prompt_id: str,
    *,
    node_id: str,
    image_index: int,
) -> tuple[bytes, str, str]:
    job = get_job(prompt_id)
    if not job["completed"]:
        raise ComfyUIError("ComfyUI job has not completed.", status_code=409)

    node_output = job["outputs"].get(node_id)
    images = node_output.get("images", []) if isinstance(node_output, dict) else []
    if not isinstance(images, list) or image_index >= len(images):
        raise ComfyUIError("Requested image was not found in this job output.", status_code=404)

    image = images[image_index]
    if not isinstance(image, dict) or image.get("type") != "output":
        raise ComfyUIError("Only ComfyUI output images can be saved as assets.", status_code=422)

    filename = image.get("filename")
    subfolder = image.get("subfolder", "")
    if (
        not isinstance(filename, str)
        or "\\" in filename
        or PurePosixPath(filename).name != filename
    ):
        raise ComfyUIError("ComfyUI returned an invalid image filename.", status_code=502)
    if (
        not isinstance(subfolder, str)
        or "\\" in subfolder
        or ".." in PurePosixPath(subfolder).parts
    ):
        raise ComfyUIError("ComfyUI returned an invalid image path.", status_code=502)

    extension = PurePosixPath(filename).suffix.lower()
    content_type = mimetypes.types_map.get(extension)
    if content_type not in {"image/png", "image/jpeg", "image/webp"}:
        raise ComfyUIError("Only PNG, JPEG, and WebP outputs can be saved.", status_code=422)

    query = urlencode({"filename": filename, "subfolder": subfolder, "type": "output"})
    request = Request(f"{_base_url()}/view?{query}", headers={"Accept": content_type})
    try:
        with urlopen(request, timeout=15) as response:
            data = response.read(50 * 1024 * 1024 + 1)
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        raise ComfyUIError("Unable to download the ComfyUI output image.", status_code=502) from exc

    if not data or len(data) > 50 * 1024 * 1024:
        raise ComfyUIError("ComfyUI output image is empty or exceeds 50 MB.", status_code=422)
    return data, filename, content_type
