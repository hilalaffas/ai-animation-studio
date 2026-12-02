#!/usr/bin/env python3
"""AI Animation Studio - command line pipeline (standard library only).

    python tools/studio.py check
    python tools/studio.py run "Horror kamishibai, papercut, limited animation" --duration 30 --auto-approve
    python tools/studio.py run "..." --reference style.png --out horror.mp4

`run` walks the whole production line through the HTTP API:
  project -> (reference image -> style guide) -> Creative Brief -> Script -> Storyboard
  -> Art Direction -> per shot: background image + narration voice -> per shot animation job
  -> render -> QC -> episode assembly -> downloads the final MP4.

Every AI/image call consumes provider quota unless the API runs with
AI_PROVIDER=mock IMAGE_PROVIDER=mock TTS_PROVIDER=mock (free offline dry run).
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
import time
import uuid
from urllib import error, request

API = os.getenv("STUDIO_API", "http://localhost:8000").rstrip("/")


# ----------------------------------------------------------------------------- HTTP
class ApiError(RuntimeError):
    pass


def call(method: str, path: str, body=None, *, timeout: int = 900, raw: bool = False):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = request.Request(f"{API}{path}", data=data, headers=headers, method=method)
    try:
        with request.urlopen(req, timeout=timeout) as resp:
            payload = resp.read()
            return payload if raw else (json.loads(payload) if payload else None)
    except error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:600]
        raise ApiError(f"{method} {path} -> HTTP {exc.code}: {detail}") from None
    except error.URLError as exc:
        raise ApiError(f"Cannot reach the API at {API} ({exc.reason}). Is `docker compose up` running?") from None


def upload(path: str, file_path: str, fields: dict[str, str]):
    boundary = uuid.uuid4().hex
    parts = []
    for key, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
    ctype = mimetypes.guess_type(file_path)[0] or "application/octet-stream"
    with open(file_path, "rb") as handle:
        content = handle.read()
    parts.append(
        (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{os.path.basename(file_path)}"\r\n'
         f"Content-Type: {ctype}\r\n\r\n").encode() + content + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    req = request.Request(f"{API}{path}", data=b"".join(parts), method="POST",
                          headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with request.urlopen(req, timeout=120) as resp:
            return json.loads(resp.read())
    except error.HTTPError as exc:
        raise ApiError(f"POST {path} -> HTTP {exc.code}: {exc.read().decode(errors='replace')[:600]}") from None


def step(title: str) -> None:
    print(f"\n==> {title}", flush=True)


# ----------------------------------------------------------------------------- commands
def cmd_check(_args) -> int:
    ok = True
    for label, path in (("API", "/health"), ("Storage", "/health/storage"), ("Render worker", "/api/v1/animation-worker")):
        try:
            print(f"[ok]   {label}: {json.dumps(call('GET', path, timeout=10))}")
        except ApiError as exc:
            ok = False
            print(f"[FAIL] {label}: {exc}")
    for label, path in (("Image providers", "/api/v1/image-providers"), ("TTS providers", "/api/v1/tts-providers")):
        try:
            items = call("GET", path, timeout=10)
            print(f"[info] {label}: " + ", ".join(
                f"{i['name']}(configured={i.get('configured')}{', default' if i.get('is_default') else ''})" for i in items))
        except ApiError as exc:
            print(f"[warn] {label}: {exc}")
    print("\nNext: python tools/studio.py run \"your idea\" --duration 30 --auto-approve")
    return 0 if ok else 1


def keyframes_for(shot_index: int, frames: int, *, zoom: float) -> list[dict]:
    """Ken-Burns style move for the background; alternates direction per shot."""
    direction = 1 if shot_index % 2 == 0 else -1
    return [
        {"frame": 1, "position": [-0.8 * direction, 0, 0], "scale": [1.0, 1.0, 1.0]},
        {"frame": frames, "position": [0.8 * direction, 0, 0], "scale": [zoom, zoom, 1.0]},
    ]


def sway_keyframes(frames: int, *, x: float) -> list[dict]:
    """Small paper-puppet sway (rotation + bob) for the character layer."""
    steps = max(2, min(8, frames // 12))
    result = []
    for i in range(steps + 1):
        frame = 1 + round(i * (frames - 1) / steps)
        tilt = 2.0 if i % 2 == 0 else -2.0
        result.append({"frame": frame, "position": [x, -5.2 + (0.15 if i % 2 else 0), 0],
                       "rotation_degrees": [0, 0, tilt]})
    return result


def cmd_run(args) -> int:
    t0 = time.time()
    step("Project")
    project_id = args.project_id or call("POST", "/api/v1/projects",
                                         {"name": args.name or args.prompt[:60], "description": args.prompt[:500]})["id"]
    print("project_id =", project_id)

    style = args.style or ""
    if args.reference:
        step("Reference image -> style guide (vision call)")
        up = upload(f"/api/v1/projects/{project_id}/image-uploads", args.reference,
                    {"source": "style_reference", "notes": "style reference"})
        asset_id = up["asset"]["id"]
        guide = call("POST", f"/api/v1/projects/{project_id}/style-analysis", {"asset_id": asset_id})
        print("style guide:", guide["style_guide"][:300])
        style = f"{style}. Match this reference style: {guide['style_guide']}".strip(". ")

    if args.brief_id:
        brief_id = args.brief_id
    else:
        step("Creative Director -> Creative Brief")
        brief = call("POST", f"/api/v1/projects/{project_id}/creative-briefs", {
            "idea": args.prompt, "duration_seconds": args.duration, "language": args.language,
            "visual_style": style or "bebas", "genre": args.genre, "tone": args.tone})
        brief_id = brief["id"]
        print("brief:", brief["title"], "| id =", brief_id)

    step("Story Editor -> Script")
    script = call("POST", f"/api/v1/creative-briefs/{brief_id}/scripts")
    print("scenes:", len(script["content"]["scenes"]))

    step("Storyboard Director -> Storyboard (uses the script)")
    storyboard = call("POST", f"/api/v1/creative-briefs/{brief_id}/storyboards")
    shots = storyboard["content"]["shots"]
    print("shots:", len(shots), "| id =", storyboard["id"])

    step("Art Director -> Art Direction")
    art = call("POST", f"/api/v1/creative-briefs/{brief_id}/art-directions")["content"]
    palette = ", ".join(c["name"] for c in art.get("color_palette", []))
    style_line = f"{art.get('visual_style', '')}. {art.get('style_summary', '')[:300]} Palette: {palette}."
    hero = art["characters"][0] if art.get("characters") else None

    asset_ids: list[str] = []
    hero_asset = None
    if hero and not args.no_character:
        step(f"Character puppet image: {hero['name']} (plain background, cut out at render time)")
        prompt = (f"Single full-body character {hero['name']}, front view, centered, isolated on a plain solid "
                  f"white background, no shadow, no text. {hero.get('silhouette', '')}. "
                  f"{'; '.join(hero.get('distinguishing_features', []))}. {hero.get('costume_and_materials', '')}. "
                  f"Style: {style_line}")[:2048]
        hero_asset = call("POST", f"/api/v1/projects/{project_id}/image-generations", {"prompt": prompt})["asset"]["id"]
        asset_ids.append(hero_asset)

    fps, width, height = args.fps, args.width, args.height
    job_ids: list[str] = []
    for index, shot in enumerate(shots):
        label = f"shot {shot['shot_number']}/{len(shots)} ({shot['duration_seconds']}s)"
        step(f"Assets + animation job: {label}")
        prompt = (f"{shot['image_prompt']}. {style_line} Wide background scene, no text, "
                  f"no characters in the foreground.")[:2048]
        bg = call("POST", f"/api/v1/projects/{project_id}/image-generations", {"prompt": prompt})["asset"]["id"]
        asset_ids.append(bg)

        audio_id = None
        spoken = (shot.get("narration") or shot.get("dialogue") or "").strip()
        if spoken and not args.no_voice:
            speech = call("POST", f"/api/v1/projects/{project_id}/speech-generations", {
                "text": spoken[:9000], "provider": args.tts})
            audio_id = speech["asset"]["id"]
            asset_ids.append(audio_id)

        frames = max(2, int(shot["duration_seconds"]) * fps)
        layers = [{"name": "background", "asset_id": bg, "cover": True, "depth": -10,
                   "keyframes": keyframes_for(index, frames, zoom=args.zoom)}]
        if hero_asset:
            layers.append({"name": "hero", "asset_id": hero_asset, "cutout": True, "depth": 0,
                           "height_units": 8.5, "pivot": [0.5, 0.0],
                           "keyframes": sway_keyframes(frames, x=-6.0 if index % 2 == 0 else 6.0)})
        manifest = {"title": f"{storyboard['title'][:150]} - shot {shot['shot_number']}", "width": width,
                    "height": height, "fps": fps, "duration_frames": frames, "animate_on": args.animate_on,
                    "background_color": "#000000", "layers": layers}
        if audio_id:
            manifest["audio_asset_id"] = audio_id

        if args.auto_approve:
            for asset in [a for a in (bg, audio_id, hero_asset) if a]:
                call("POST", f"/api/v1/projects/{project_id}/assets/{asset}/approvals",
                     {"decision": "approved", "reviewer_label": "cli-auto"})
        job = call("POST", f"/api/v1/projects/{project_id}/animation-jobs", manifest)
        job_ids.append(job["id"])
        done = call("POST", f"/api/v1/animation-jobs/{job['id']}/render")
        print(f"   rendered in {done.get('render_duration_ms')} ms -> asset {done['output_asset_id']}")
        qc = call("POST", f"/api/v1/animation-jobs/{job['id']}/qc")
        if qc["status"] != "passed":
            failed = [c["name"] for c in qc["checks"] if not c["passed"]]
            raise ApiError(f"QC failed for {label}: {failed}")
        if args.auto_approve:
            call("POST", f"/api/v1/projects/{project_id}/assets/{done['output_asset_id']}/approvals",
                 {"decision": "approved", "reviewer_label": "cli-auto"})

    step("Episode assembly (FFmpeg concat)")
    episode = call("POST", f"/api/v1/projects/{project_id}/episodes",
                   {"title": storyboard["title"][:190] or "Episode", "animation_job_ids": job_ids})
    episode = call("POST", f"/api/v1/episodes/{episode['id']}/assemble")
    out = args.out
    with open(out, "wb") as handle:
        handle.write(call("GET", f"/api/v1/assets/{episode['output_asset_id']}/download", raw=True, timeout=300))
    print(f"\nDONE in {time.time() - t0:.0f}s -> {os.path.abspath(out)}")
    print(f"project_id={project_id} brief_id={brief_id} episode_id={episode['id']} (status: {episode['status']})")
    print("Open http://localhost:3000/approvals to review assets; final-episode approval is a separate human step.")
    return 0


def main() -> int:
    global API
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--api", default=API, help="API base URL (default: $STUDIO_API or http://localhost:8000)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="verify API, storage, worker and providers")
    run = sub.add_parser("run", help="prompt -> final MP4")
    run.add_argument("prompt")
    run.add_argument("--name"); run.add_argument("--project-id"); run.add_argument("--brief-id")
    run.add_argument("--reference", help="reference image (JPEG/PNG/WebP) whose art style is copied")
    run.add_argument("--style", help="extra style text, e.g. 'kamishibai, papercut, limited animation, dark horror'")
    run.add_argument("--genre", default="bebas"); run.add_argument("--tone", default="bebas")
    run.add_argument("--duration", type=int, default=30, help="total seconds (15-900)")
    run.add_argument("--language", choices=["id", "en"], default="id")
    run.add_argument("--width", type=int, default=640); run.add_argument("--height", type=int, default=360)
    run.add_argument("--fps", type=int, default=12, help="12 suits limited animation")
    run.add_argument("--animate-on", type=int, default=2, help="hold each pose N frames (limited animation)")
    run.add_argument("--zoom", type=float, default=1.12)
    run.add_argument("--tts", default=os.getenv("TTS_PROVIDER", "piper"))
    run.add_argument("--no-voice", action="store_true"); run.add_argument("--no-character", action="store_true")
    run.add_argument("--auto-approve", action="store_true",
                     help="approve every generated asset automatically (skips the human review gate)")
    run.add_argument("--out", default="episode.mp4")
    args = parser.parse_args()
    API = args.api.rstrip("/")
    try:
        return cmd_check(args) if args.command == "check" else cmd_run(args)
    except ApiError as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
