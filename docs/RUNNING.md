# Running AI Animation Studio (Windows / PowerShell)

> Verified in review (2026-12-01): API, PostgreSQL, storage, render worker, CLI pipeline and web build were
> run against real PostgreSQL 16 + an S3-compatible store + real FFmpeg. **Docker itself could not be run in
> the review sandbox**, so `docker compose up` / the Dockerfiles are validated by reading only. If a container
> fails, paste `docker compose logs --tail 120 <service>` (never paste `.env`).

## 0. Prerequisites
Docker Desktop (Compose v2) · Python 3.10+ (only for `tools/studio.py`) · Node 20+ (only for the web UI).

## 1. Configure
```powershell
Set-Location E:\Project\ai-animation-studio
Copy-Item .env.example .env   # only if .env does not exist yet
notepad .env                  # passwords, GEMINI_API_KEY, CLOUDFLARE_* ; keep S3_* == RUSTFS_*
```
For a **free dry run** you need no keys at all (see 2b).

## 2a. Start the backend (real providers)
```powershell
docker compose config --quiet
docker compose --profile animation up -d --build db rustfs api animation-worker
docker compose ps
python tools/studio.py check          # API, storage, render worker, providers
```
Optional: voice `docker compose --profile tts up -d --build piper` · n8n `docker compose --profile automation up -d n8n`.

## 2b. Free offline dry run (mock AI + images + voice)
```powershell
.\scripts\start.ps1 -Mock -NoWeb
python tools/studio.py run "Horror kamishibai, desa malam, papercut" --duration 20 --auto-approve --out dry.mp4
```
Produces a real MP4 (placeholder pictures/tones) and proves the whole plumbing works. Restart without `-Mock`
(`.\scripts\start.ps1`) to go back to real providers.

## 3. Run the whole pipeline from the CLI
```powershell
python tools/studio.py run "Create a horror animation in Kamishibai style, papercut aesthetic, limited animation, very dark atmosphere" `
  --style "kamishibai, papercut, limited animation, dark horror" --duration 30 --language en `
  --reference .\my-style.png --auto-approve --out horror.mp4
```
Steps printed: project → (reference → style guide) → Creative Brief → Script → Storyboard → Art Direction →
character puppet image → per shot background + narration + animation job → render → QC → episode → MP4.
Real providers consume quota: ~5 text calls (+1 vision) and 1 character + 1 background image per shot.
Without `--auto-approve` the run stops at the human gate (HTTP 409): approve assets at
`http://localhost:3000/approvals`, or set `APPROVAL_MODE=auto` in `.env`.
Resume after a failure: `--project-id <id> --brief-id <id>` reuses the existing brief (no new brief call).

## 4. Web UI
```powershell
Set-Location apps\web
npm install        # do NOT reuse a node_modules copied from another OS
npm run dev        # http://localhost:3000
```
Pages: `/` image desk · `/audio` voice desk · `/approvals` review queue. Projects are created by the CLI or Swagger
(`http://localhost:8000/docs` → `POST /api/v1/projects`); the web UI then lists them. A pipeline page is on the roadmap.

## 5. Tests
```powershell
Set-Location apps\api; pip install -r requirements-dev.txt; python -m pytest -q tests
```

## 6. Troubleshooting (causes actually found in the code)
| Symptom | Cause | Fix |
|---|---|---|
| `Project creation failed. Check database and RustFS` | Bucket never existed on a fresh RustFS volume | Fixed: API now creates `S3_BUCKET` at startup. Check `GET /health/storage` |
| `studio-n8n` restarts forever | n8n needs database `n8n`; only `POSTGRES_DB` exists | n8n is now opt-in. Existing volume: `docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "CREATE DATABASE n8n"'` |
| Storyboard/script `502 invalid JSON` or timeouts, `.env` timeouts ignored | Commit `246f5db` reverted `GEMINI_*_TIMEOUT_SECONDS` to fixed 12 s/25 s | Fixed (restored). Set 90/150 and `AI_MAX_OUTPUT_TOKENS=8192` in `.env`, then `docker compose up -d --force-recreate api` |
| `429` AI budget | Default 5 requests/minute; a run needs ~5 text calls | Raise `AI_MAX_REQUESTS_PER_MINUTE` |
| `409 ... must have a current approved decision` | Manual review gate by design | `--auto-approve`, `/approvals`, or `APPROVAL_MODE=auto` |
| `Episode duration must total 5 to 10 minutes` | Hard-coded limit | Now `EPISODE_MIN_SECONDS` / `EPISODE_MAX_SECONDS` (default 1..3600) |
| `Animation render worker is not running` | Worker is a compose *profile* | `docker compose --profile animation up -d --build animation-worker` |
| Episode assemble `503 could not be saved` on PostgreSQL | FK ordering bug (asset row not flushed) | Fixed in `episode_routes.py` |
| `npm run lint` crashed | Legacy FlatCompat config with Next 16 | Fixed; lint now runs (10 pre-existing React-hook rule errors remain, not runtime errors) |
| API refuses to start: `KeyError DATABASE_URL` | Running uvicorn outside compose | Use compose, or export `DATABASE_URL` + `S3_*` |

## 7. Security reminder
`.env` holds real secrets. Do not zip/share it; if it was shared, rotate the Gemini, Cloudflare and RustFS keys.
