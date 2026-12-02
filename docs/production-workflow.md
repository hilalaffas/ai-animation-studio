# Production workflow contract

This document maps the six product phases to one production flow. FastAPI owns validation,
provider calls, persistence, and job state. n8n coordinates API calls and waits for human decisions;
it does not read or write PostgreSQL or RustFS directly.

## End-to-end flow

| Order | Phase | Input | Work and persisted output | Gate before the next step |
|---|---|---|---|---|
| 1 | Foundation | Idea, project name | Create project and tasks; PostgreSQL stores status and RustFS stores project files. | Project and task exist; task status can be read back after update. |
| 2 | AI Employees | Project idea and constraints | Creative Director creates a brief; Story Editor creates and revises versioned scripts; Storyboard and Art Director create production documents from the current script revision. | Required documents validate and persist. Revisions create new versions; they do not overwrite prior versions. |
| 3 | Art & Audio | Current Art Direction and script dialogue | Generate images through the selected image provider or upload manually; link character sheets; synthesize or upload audio; every file becomes a project asset with provider/source metadata. | Each image/audio asset enters the approval queue as `pending`. A human records `approved`, `changes_requested`, or `rejected`; only approved references may be consumed by animation. |
| 4 | Animation Engine | Approved character/background/audio assets and a versioned animation JSON | Validate scene/shot timing and layer references; the 2D compositor (Pillow) builds the layer/puppet hierarchy and renders frames; FFmpeg encodes them with the selected audio into a video asset. Keep the job manifest, render output, and logs tied to the project. | A render must pass basic technical checks and remain pending human approval before it is treated as a final scene. |
| 5 | QC & Production Automation | Approved scene renders and episode plan | QC checks duration, missing media, audio/video synchronization, render errors, and project continuity; failed checks create actionable revisions. Save checkpoints and bounded retry state. | QC must pass and a human records final episode approval. Failures cannot silently advance the episode. |
| 6 | Scaling | Approved, versioned production jobs | Schedule independent scenes on on-demand workers; track provider/GPU cost; collect episode analytics; reuse approved assets and documents. | Each episode retains its own review and final approval history; parallel jobs cannot overwrite another scene's output. |

## State and review rules

- FastAPI/PostgreSQL are the source of truth for projects, tasks, revisions, approvals, and job state.
- RustFS stores binary assets. Database records hold the project ID, asset ID, content type, provider,
  model, prompt/source metadata, and status needed to retrieve each asset.
- An asset approval is append-only. The latest decision determines its current status; earlier
  decisions remain visible in history. New generated or uploaded assets start pending.
- `changes_requested` returns the work to its owning stage and creates a new revision or replacement
  asset. Do not mutate the previously reviewed artifact in place.
- A QC result is evidence, not approval. A person must explicitly approve final production output.
- n8n can resume from persisted API state after a failed run. It must not create duplicates when a
  previous API operation already succeeded; use stable IDs/idempotency keys when those contracts are
  available.

## Retry, checkpoint, and budget rules

- Retry only transient network, timeout, or provider overload errors. Respect `Retry-After` and use a
  small configured retry limit.
- Do not retry invalid input, missing configuration, authentication failures, or billing/spend-cap
  errors without an operator change.
- Record the failed stage, request/job ID, attempt count, and last error. Resume from the last saved
  checkpoint rather than repeating completed AI or rendering work.
- AI calls go through the FastAPI execution/budget layer. n8n must not hold model keys or call model
  providers directly. A separate provider fallback is bounded and recorded as another attempt.
- Human approval waits do not consume AI/GPU resources. Continue only after a decision or explicit
  revision request.

## Current implementation boundary

Foundation persistence, Phase 2 production-document agents, image generation/manual upload,
character sheet linking, local Piper TTS, and the Phase 3 asset approval queue are present in the
current workspace. Animation JSON/compositor/FFmpeg jobs, QC/checkpoints, episode-level approval, and
multi-worker scaling still need implementation. The existing n8n project-intake workflow is a
separate example and is not yet the end-to-end production orchestrator.
