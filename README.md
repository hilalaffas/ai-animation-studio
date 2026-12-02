# AI Animation Studio

Project-based, AI-assisted animation production backend. A creative idea becomes structured,
reusable production artifacts (brief, script, storyboard, art direction, images) stored per
project. This file is the working brief for humans **and AI coding agents (Codex, Claude)**.
Read it fully before changing code.

## Decisions already made (do not reverse without being asked)

1. **ComfyUI was removed.** The developer's laptop has only Intel HD Graphics 620 (no NVIDIA/CUDA),
   so a local ComfyUI worker is impractical. Do **not** reintroduce ComfyUI or `COMFYUI_*` env vars.
   The orphaned `comfyui_jobs` table may still exist in existing databases; it is harmless and must
   not be dropped automatically.
2. **Image generation = provider abstraction, selectable provider and model per request.**
   Code: `apps/api/app/services/images/` (`base`, `factory`, `providers/`), routes in
   `image_generation_routes.py`, persistence in `image_generation_model.py` (`image_generations`
   table: prompt, provider, model, seed, linked asset). Providers:
   - `cloudflare` (default, free daily allocation): Cloudflare Workers AI. Default model
     `CLOUDFLARE_IMAGE_MODEL` = `@cf/black-forest-labs/flux-1-schnell`. Callers may request another
     model only if it is in the `CLOUDFLARE_IMAGE_MODELS` allowlist, so nobody can trigger arbitrary
     or paid models. Only FLUX.1 schnell is verified against the docs; other models (especially
     those labelled "Third-party" in the Cloudflare dashboard) may use different request/response
     schemas or pricing and must be tested before being added to the allowlist.
   - `gemini` (optional): Gemini image model via `google-genai`. Google's pricing page lists native
     image generation as unavailable on the free API tier, so this normally needs a billed project;
     without quota the API returns 429. The model id is never guessed: set `GEMINI_IMAGE_MODEL`.
   More providers (Comfy Cloud, rented GPU, ...) can be added later as new providers behind the same
   interface without changing the endpoint.
3. **Text/LLM generation uses Gemini only through `execute_ai_request()`** (budget reservation,
   usage ledger, fallback). Never call Gemini text generation directly from a feature.
4. **Free-tier discipline.** Image calls consume provider quota. Validate input and check
   project/storage configuration *before* calling a provider (the image route already does).
   Do not add retries or loops that silently multiply calls.

5. **Animation engine = 2D compositor (Pillow + FFmpeg), not Blender** (decided 2026-12-01, see
   `docs/ARCHITECTURE.md` section 5). Blender is a manual 3D/animation program, not AI; it was only used to slide flat
   PNG planes. Code: `apps/animation/compositor.py`, manifest contract in `apps/api/app/animation_schemas.py`.
6. **Offline mock providers exist** (`AI_PROVIDER=mock`, `IMAGE_PROVIDER=mock`, `TTS_PROVIDER=mock`). Keep them in sync:
   `apps/api/tests/test_mock_contracts.py` validates them against the real parsers.
7. **Review gate** is `APPROVAL_MODE=manual|auto` (`apps/api/app/approval_policy.py`).

## Documentation map

- [`docs/RUNNING.md`](docs/RUNNING.md) - how to run (backend, CLI, web, dry run) and troubleshooting.
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) - end-to-end workflow, agent roles, manifest contract, ADRs, known gaps.
- [`docs/ROADMAP.md`](docs/ROADMAP.md) - milestones with acceptance gates.
- [`docs/production-workflow.md`](docs/production-workflow.md) - stage/approval/retry contract.

Quick start: `.\scripts\start.ps1 -Mock -NoWeb` then
`python tools/studio.py run "idea" --duration 20 --auto-approve --out test.mp4`.

## Stack

FastAPI (Python 3.12) · Next.js 16 · SQLAlchemy 2 · PostgreSQL 17 · RustFS (S3-compatible, via boto3) ·
Gemini (`google-genai`) · n8n (not used by the backend yet) · Docker Compose.
Dashboard: `http://localhost:3000`; API: `http://localhost:8000` (Swagger at `/docs`). Compose bind-mounts `./apps/api` and runs
`uvicorn --reload`; `.env` is read when the container is (re)created, so after changing `.env` run
`docker compose up -d --force-recreate api`.

### Local image desk

The Next.js dashboard supports project selection, provider/model selection, AI image generation,
manual image upload, image preview, a combined project image library, and a Voice Desk at `/audio`.
Asset reviews are available at `/approvals`.
The stage order and approval/retry contract is documented in [`docs/production-workflow.md`](docs/production-workflow.md).
API CORS allows the local
origins `http://localhost:3000` and `http://127.0.0.1:3000` by default; override with the comma-separated
`FRONTEND_ORIGINS` environment variable when using another local origin.

From PowerShell at the repository root:

```powershell
Set-Location apps/web
npm install
npm run dev
```

The web app defaults to `http://localhost:8000` for the API. To change it, copy
`.env.local.example` to `.env.local` and edit `NEXT_PUBLIC_API_BASE_URL`.

## Layout

### API (`apps/api/app/`)

| Path | Role |
|---|---|
| `main.py` | App + router registration only (`Base.metadata.create_all` at startup) |
| `*_routes.py` | HTTP routers: `system`, `project`, `asset`, `ai`, `creative_director`, `storyboard`, `script`, `art_direction`, `image_generation`, `image_upload`, `character_sheet`, `speech`, `asset_approval` |
| `*_model.py`, `models.py` | SQLAlchemy models. A model module must be imported (via its router) before `create_all` runs |
| `*_schemas.py`, `schemas.py` | Pydantic contracts |
| `storage.py` | RustFS/S3 helpers (project prefixes, upload/download/delete) |
| `services/gemini.py` | Gemini primary/fallback model + timeouts |
| `services/ai/` | `execution`, `budget`, `usage`, `factory`, `providers/gemini_provider`, and feature services (`creative_director`, `storyboard`, `script_editor`, `art_director`) |
| `services/images/` | `base` (contracts, magic-byte image detection, shared timeout), `factory` (provider registry, `IMAGE_PROVIDER` default), `providers/cloudflare.py`, `providers/gemini.py` |
| `services/tts/` | Swappable TTS contract and provider registry; Piper HTTP adapter and mock |
| `style_reference_routes.py`, `services/ai/style_reference.py` | Reference image -> text style guide (vision) |
| `approval_policy.py` | `APPROVAL_MODE` manual/auto review gate |

### Other apps and tools

| Path | Role |
|---|---|
| `apps/animation/` | Render worker: `compositor.py` (Pillow layers -> frames), `worker_app.py` (`/render`, `/inspect`, `/assemble`), FFmpeg |
| `tools/studio.py` | CLI: `check` and `run` (prompt -> MP4) |
| `scripts/start.ps1` | Windows one-command start (`-Mock`, `-NoWeb`) |
| `apps/api/tests/` | pytest: mock contracts, compositor |

### Web (`apps/web/`)

Next.js image desk for generation, upload, and character sheets; `/audio` is the local TTS desk and
`/approvals` is the project asset approval queue.

## API (current)

- System: `GET /`, `GET /health`, `GET /health/storage`
- Projects/tasks: `POST|GET /api/v1/projects`, `POST|GET /api/v1/projects/{project_id}/tasks`,
  `GET|PATCH|DELETE /api/v1/tasks/{task_id}`
- Assets: `POST|GET /api/v1/projects/{project_id}/assets`, `GET /api/v1/assets/{asset_id}/download`,
  `DELETE /api/v1/assets/{asset_id}`
- AI usage: `POST /api/v1/ai/test`, `GET /api/v1/ai/usage`, `GET /api/v1/ai/usage/summary`
- Creative brief: `POST|GET /api/v1/projects/{project_id}/creative-briefs`, `GET /api/v1/creative-briefs/{brief_id}`
- Script: `POST|GET /api/v1/creative-briefs/{brief_id}/scripts`, `GET /api/v1/scripts/{script_id}`,
  `GET|POST /api/v1/scripts/{script_id}/revisions`
- Storyboard: `POST|GET /api/v1/creative-briefs/{brief_id}/storyboards`, `GET /api/v1/storyboards/{storyboard_id}`
- Art direction: `POST|GET /api/v1/creative-briefs/{brief_id}/art-directions`, `GET /api/v1/art-directions/{art_direction_id}`
- Style reference (vision, uses AI quota): `POST /api/v1/projects/{project_id}/style-analysis` body `{"asset_id": UUID, "notes": str|null}`
- Animation/episodes: `POST|GET /api/v1/projects/{id}/animation-jobs`, `POST /api/v1/animation-jobs/{id}/render|qc|retry`, `POST|GET /api/v1/projects/{id}/episodes`, `POST /api/v1/episodes/{id}/assemble|qc|approvals`
- Character sheets: `GET|POST /api/v1/projects/{project_id}/character-sheets` to list registered sheets or link an existing project image to a character and Art Direction.
- **Images:**
  - `GET /api/v1/image-providers` -> providers with `configured`, `is_default`, `default_model`, enabled `models` (no secrets).
  - `POST /api/v1/projects/{project_id}/image-generations`
    body `{"prompt": str (1-2048), "provider": str|null, "model": str|null, "steps": int 1-8 (default 4), "seed": int|null, "character_sheet": {"art_direction_id": UUID, "character_name": str}|null}`
    -> `201` `{"asset": AssetRead, "generation": ImageGenerationRead}`. `seed` is currently
    ignored by both Cloudflare REST and Gemini; `steps` is ignored by Gemini. Errors: 404 project,
    422 validation / unknown provider /
    model not enabled / provider rejection, 429 provider quota, 502 provider failure, 503 not configured /
    storage failure, 504 provider timeout. When `character_sheet` is supplied, the API validates the
    character against that Art Direction, builds a consistent reference-sheet prompt from its visual
    description, and links the resulting image to the character sheet record.
  - `GET /api/v1/projects/{project_id}/image-generations?limit=` -> history (newest first).
  - `POST /api/v1/projects/{project_id}/image-uploads` -> manually add a JPEG, PNG, or WebP image
    (max 20 MiB) generated outside the system, for example in Gemini Web. Multipart fields:
    required `file`; optional `source` (default `manual_web`), `provider`, `model`, `prompt`, `notes`,
    and paired `art_direction_id` + `character_name`. When the character fields are supplied, the
    image is also registered as a character sheet.
    The response contains both `asset` and `upload`; download the image with
    `GET /api/v1/assets/{asset_id}/download`.
  - `GET /api/v1/projects/{project_id}/image-uploads` -> manual upload history (newest first,
    up to 100 records).
  - `GET /api/v1/projects/{project_id}/character-sheets` -> registered character sheet images.
  - `POST /api/v1/projects/{project_id}/character-sheets` -> link an existing image asset to an
    Art Direction character, for images already uploaded or generated before this workflow.
  - Images are stored at `projects/{project_id}/assets/{asset_id}.{jpg|png|webp}`; the content type is
    detected from the image bytes, not assumed.
- **Text to speech (Piper, local CPU):**
  - `GET /api/v1/tts-providers` -> provider configured/available status and installed voices.
  - `POST /api/v1/projects/{project_id}/speech-generations` body
    `{"text": str (1-10000), "provider": "piper", "voice": str|null, "length_scale": number (0.5-2)}`
    -> `201` WAV asset and persisted generation record. Piper must be running; audio is limited to
    50 MiB and saved through RustFS. `GET /api/v1/projects/{project_id}/speech-generations?limit=`
    lists saved generations. Audio is playable/downloadable through the asset download endpoint.
  - Optional service: `docker compose --profile tts up -d --build piper`. On first start it downloads
    the configured voice into the persistent `piper_data` volume; it is not started by default.
    Default voice is Indonesian `id_ID-news_tts-medium`. Review its model card and dataset rights
    before public or commercial use. To stop only Piper, run `docker compose stop piper`.
- **Asset approval:**
  - `GET /api/v1/projects/{project_id}/asset-approvals?media_type=all&status=pending&limit=100`
    -> review queue for image, audio, and video assets. New assets begin as `pending`.
  - `POST /api/v1/projects/{project_id}/assets/{asset_id}/approvals` body
    `{"decision": "approved|changes_requested|rejected", "comment": str|null, "reviewer_label": str|null}`
    -> append-only review decision. `GET /api/v1/projects/{project_id}/assets/{asset_id}/approvals`
    returns the decision history. A later decision supersedes the current status without deleting
    earlier decisions. The local dashboard is `/approvals`; approvals are never automatic.

## Environment variables (never commit real values; see `.env.example`)

- Core: `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `N8N_ENCRYPTION_KEY`
  (`DATABASE_URL` is built by `compose.yml`)
- Storage: `RUSTFS_ACCESS_KEY`, `RUSTFS_SECRET_KEY`, `S3_ENDPOINT_URL`, `S3_ACCESS_KEY`,
  `S3_SECRET_KEY`, `S3_BUCKET`, `S3_REGION`
- Gemini text: `GEMINI_API_KEY`, `GEMINI_MODEL`; budget: `AI_MAX_REQUESTS_PER_MINUTE`,
  `AI_MAX_REQUESTS_PER_DAY`, `AI_PROJECT_MAX_REQUESTS_PER_DAY`, `AI_MONTHLY_TOKEN_LIMIT`,
  `AI_MAX_OUTPUT_TOKENS`
- Images (general): `IMAGE_PROVIDER` (default `cloudflare`), `IMAGE_REQUEST_TIMEOUT_SECONDS` (default 120)
- Images (Cloudflare): `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, optional `CLOUDFLARE_IMAGE_MODEL`,
  optional `CLOUDFLARE_IMAGE_MODELS` (comma-separated allowlist)
- Images (Gemini, optional, usually billed): reuses `GEMINI_API_KEY`; requires `GEMINI_IMAGE_MODEL`;
  optional `GEMINI_IMAGE_MODELS` (comma-separated allowlist)
- Pipeline: `AI_PROVIDER` (gemini|mock), `TTS_PROVIDER` (piper|mock), `APPROVAL_MODE` (manual|auto), `EPISODE_MIN_SECONDS`/`EPISODE_MAX_SECONDS`,
  `RENDER_TIMEOUT_SECONDS`, `FFMPEG_MUX_TIMEOUT_SECONDS`
- TTS (optional): `PIPER_BASE_URL` (default `http://piper:5000` inside Compose),
  `PIPER_VOICE` (default `id_ID-news_tts-medium`), and `TTS_REQUEST_TIMEOUT_SECONDS` (default 120)

Operational note: storyboard generation needs more output tokens and time than the defaults
(`AI_MAX_OUTPUT_TOKENS` ~8192; `GEMINI_MODEL_TIMEOUT_SECONDS` ~90, `GEMINI_TOTAL_TIMEOUT_SECONDS` ~150).
These env vars were silently dropped by commit `246f5db` and are restored; do not hard-code them again.

## How to add an image provider

1. Create `services/images/providers/<name>.py` with a class exposing `name`, a classmethod `info()`
   (returns `configured`, `default_model`, `models`; must never raise or expose secrets) and
   `async generate(prompt, *, steps, seed, model=None) -> ImageGenerationResult`
   (see `services/images/base.py`). Run blocking SDK/HTTP calls with `asyncio.to_thread`.
   Raise `ImageProviderError(message, status_code=...)` for every failure; never leak tokens or raw
   provider bodies in messages or logs. Enforce a model allowlist. Detect the image type with
   `detect_image_type`.
2. Register the class in `PROVIDERS` in `services/images/factory.py`; it becomes selectable via
   `IMAGE_PROVIDER` and the request's `provider` field.
3. Keep `image_generation_routes.py` provider-agnostic. Add tests with a mocked HTTP layer / fake SDK client.

## Working conventions

- Developer environment: Windows + PowerShell + Docker Compose, workspace `E:\Project\ai-animation-studio`.
  Prefer complete, copy-paste-ready PowerShell commands and **Git patches** over hand-editing steps.
- Patch workflow: `git apply --check` -> `git apply` -> `git diff --check` -> build/tests -> commit/push.
  Never `git apply --reject`.
- **Never** run `docker compose down -v` or delete `postgres_data`, `rustfs_data`, `n8n_data`.
- Never print, request or commit `.env`, API keys, RustFS keys or DB passwords.
- Local-only files are git-ignored: `.env`, `backup/`, `AGENTS.md`, `__pycache__/`. Do not commit them.
- Treat local runtime state and GitHub `main` as separate; a local change is not on GitHub until pushed.
- Keep new route groups in their own router module; do not grow `main.py`.
- Tell the developer when testing an endpoint consumes AI or image-provider quota.

## Known debt / TODO (priority order)

1. No Alembic: schema comes from `create_all()`. Add migrations before further schema changes.
2. No automated test suite (add API/service tests incl. Gemini fallback, malformed JSON, budget limits,
   image provider errors).
3. Add a per-day image request cap to protect the free allocation.
4. Reject truncated Gemini text responses via `finish_reason`; make `max_output_tokens`/timeouts
   per-feature options of `execute_ai_request()`.
5. No authentication/authorization; do not expose the API beyond localhost.
6. Pin the n8n image (currently `latest`); verify the `n8n` database exists on fresh volumes.
7. Character consistency across generated images is unsolved with API-only providers (no LoRA/ControlNet);
   plan around reference images or a provider that supports them.
