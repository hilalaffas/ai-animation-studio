# Roadmap

Maps the original six product phases to the work still needed for the goal in `ARCHITECTURE.md`.
Order matters: each milestone ends with an acceptance gate you can run.

## Status of the original six phases
| Phase | Gate | Status |
|---|---|---|
| 1 Foundation | create task, status persists | ✅ |
| 2 AI Employees | script generated and revised | ✅ (Gemini only; mock for tests) |
| 3 Art & Audio | consistent characters + audio | 🟡 images, uploads, sheets, Piper, approvals exist; consistency unsolved |
| 4 Animation Engine | one scene animated | ✅ compositor (Blender dropped) |
| 5 QC & Automation | 5–10 min episode approved | 🟡 technical QC, episode approval exist; no retries/queue; length limit now configurable |
| 6 Scaling | many episodes, GPU, analytics | ❌ |

## M1 — Verify on real providers (1–2 days) ← do this first
- Put real keys in `.env`; `python tools/studio.py run "..." --duration 20 --auto-approve` with Gemini + Cloudflare + Piper.
- Fix whatever the live run reveals (vision input shape, timeouts, JSON drift, image aspect ratios).
- Add the creative-brief beat-duration normalisation (storyboard already tolerates small drift).
- **Gate:** a 30 s horror clip from a prompt, and one using `--reference`.

## M2 — Server-side orchestrator + web page (3–5 days)
- `pipeline_runs` + `pipeline_steps` tables (status, attempt, last error, artifact ids); idempotent resume per step.
- `POST /api/v1/pipeline/runs` (prompt, style, reference asset, duration, approval mode) running in a background worker;
  `GET` for progress. The CLI becomes a thin client of it.
- Web `/studio` page: prompt box, reference upload, live step list, final video player, approve/redo per step.
- Make render/QC/assemble asynchronous (job rows exist; add a worker loop or RQ/Redis).
- **Gate:** run entirely from the browser, survive an API restart mid-run.

## M3 — Better motion (3–5 days)
- Animation Director agent: storyboard shot → layers/keyframes JSON (validated by the existing schema).
- Multiple characters per shot, props, parallax layers, simple eases, camera shake/flicker/vignette for horror, subtitles.
- Papercut look: paper texture overlay, edge shadows, `animate_on` 2–3.
- **Gate:** two characters interact in one shot; looks papercut, not slideshow.

## M4 — Audio (3–4 days)
- Voice cast: character → Piper voice (Art Director outputs it; `speech-generations` already accepts `voice`).
- Dialogue vs narration timing from script; music and SFX tracks (royalty-free library or generator provider); mixing/ducking in FFmpeg.
- **Gate:** distinct voices per character, ambient bed under narration.

## M5 — Visual consistency and style fidelity (open-ended)
- Provider with reference-image / IP-adapter / LoRA support (hosted GPU or Comfy Cloud) behind the existing image interface.
- Character sheet → puppet parts pipeline (head/arms) for real rigging with `parent`.
- Background removal model instead of flat-backdrop chroma key.
- **Gate:** the same character is recognisable across 10 shots.

## M6 — Production hardening
Alembic migrations, tests in CI (pytest already added), auth + project ownership, budget caps per provider,
pricing table, observability, backups, pinned images, bounded provider fallback (GPT/Claude reviewers per the AGENTS plan).

## Maintenance rules for contributors (humans and Codex)
- Text/vision LLM calls only through `execute_ai_request()`.
- Every new provider gets a `mock` twin or a contract test; keep `tests/test_mock_contracts.py` green.
- Do not reintroduce ComfyUI or Blender without an ADR entry in `ARCHITECTURE.md` §5.
- Before merging: `python -m pytest -q apps/api/tests`, `python -m compileall -q apps/api/app`,
  `python tools/studio.py run ... ` against mock providers.
