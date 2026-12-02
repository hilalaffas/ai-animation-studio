# Architecture and production workflow

Status legend: ✅ implemented and run in review · 🟡 implemented, not run against the live provider · ❌ missing.

## 1. Goal

One user prompt (optionally with a reference image) becomes a finished animated video, produced by role-based AI
agents that hand structured artifacts to each other, with an optional human review gate.

Worked example: *"Horror animation, Kamishibai style, papercut aesthetic, limited animation, very dark. If a
reference image is attached, copy its art style."*

## 2. End-to-end flow

```mermaid
flowchart TD
  U[User prompt + optional reference image] --> SA[Style Analyst<br/>vision: image -> text style guide 🟡]
  U --> CD
  SA --> CD[Creative Director -> Creative Brief ✅]
  CD --> SE[Story Editor -> Script, versioned revisions ✅]
  SE --> SB[Storyboard Director -> shots with narration/dialogue/prompts ✅]
  CD --> AD[Art Director -> palette, characters, continuity rules ✅]
  SE --> AD
  SB --> ART
  AD --> ART[Art department]
  ART --> BG[Background image per shot ✅ provider-abstracted]
  ART --> CH[Character puppet image on plain backdrop ✅]
  ART --> VO[Narration voice per shot ✅ Piper / mock]
  BG & CH & VO --> GATE{Review gate<br/>APPROVAL_MODE manual/auto ✅}
  GATE --> AN[Animation job per shot: manifest of layers + keyframes ✅]
  AN --> RC[2D compositor: Pillow frames -> FFmpeg MP4 ✅]
  RC --> QC[QC: codec, size, fps, duration, audio ✅]
  QC --> EP[Episode assembly: FFmpeg concat ✅]
  EP --> FA[Final human approval ✅]
```

Everything above is driven today by `tools/studio.py run` (CLI). A server-side orchestrator and a web page for it
are the next milestone (see ROADMAP).

## 3. Components

| Component | Tech | Responsibility |
|---|---|---|
| `apps/api` | FastAPI, SQLAlchemy, PostgreSQL | Source of truth: projects, briefs, scripts, storyboards, art directions, assets, approvals, animation jobs, episodes, AI budget/usage ledger |
| `apps/api/app/services/ai` | Gemini via `execute_ai_request()` | **All** text/vision LLM calls (budget reservation, fallback, usage log). `AI_PROVIDER=mock` for offline tests |
| `services/images`, `services/tts` | provider registries | Cloudflare FLUX / Gemini / mock images; Piper / mock voice |
| `apps/animation` | FastAPI worker, Pillow, FFmpeg | `/render` (manifest → MP4), `/inspect` (QC), `/assemble` (episode). CPU only |
| RustFS (S3) | boto3 | Binary assets under `projects/{id}/assets/...` |
| `apps/web` | Next.js 16 | Image desk, voice desk, approvals queue |
| `tools/studio.py` | stdlib | CLI pipeline runner and health check |
| n8n | optional profile | Not used by the backend yet; reserved for scheduling/human-in-the-loop |

### Agent roles
| Role | Input | Output | Endpoint |
|---|---|---|---|
| Style Analyst 🟡 | reference image asset | ≤600-char text style guide | `POST /projects/{id}/style-analysis` |
| Creative Director ✅ | idea, genre, duration, style, language | Creative Brief (beats sum = duration) | `POST /projects/{id}/creative-briefs` |
| Story Editor ✅ | brief | Script revisions (scenes, dialogue) | `POST /creative-briefs/{id}/scripts`, `/scripts/{id}/revisions` |
| Storyboard Director ✅ | brief **+ latest script** | shots: framing, narration, image/video prompts | `POST /creative-briefs/{id}/storyboards` |
| Art Director ✅ | brief + latest script | palette, character direction, continuity/avoid rules, master prompt | `POST /creative-briefs/{id}/art-directions` |
| Animation Director ❌ | storyboard shot + assets | layers + keyframes per shot | CLI uses a fixed Ken-Burns + sway template today |
| QC ✅ (technical only) | rendered MP4 | pass/fail checks | `POST /animation-jobs/{id}/qc` |

## 4. Animation manifest contract (renderer-independent)
Defined in `apps/api/app/animation_schemas.py`; semantics in the docstring of `apps/animation/compositor.py`.
World = 16 units high, origin at frame centre, +x right, +y up. Layer: `asset_id`, `parent`, `depth`, `height_units`,
`pivot` (x from left, y from **bottom**), `cutout` (key out a flat backdrop), `cover` (fill the frame),
`keyframes[]` (`position`, `rotation_degrees[z]`, `scale[x,y]`, linear interpolation, held at the ends).
Scene: `width,height,fps,duration_frames,audio_asset_id,background_color,animate_on` (hold each pose N frames =
limited animation).

## 5. Decisions (ADR summary)
1. **No ComfyUI/local GPU** (laptop has Intel HD 620). Images come from remote providers behind one interface.
2. **Blender removed (2026-12-01).** Blender here is *not AI*: it is the classic 3D/animation program, and the old
   worker ran it headless only to slide flat PNG rectangles with keyframes. For Kamishibai/papercut/limited animation
   that adds a very large image (apt Blender + deps, >1 GB), a typical OpenGL-context requirement (EEVEE) in a
   CPU-only container (not reproduced here: Docker was unavailable in review), and slow startup, for no visual gain.
   By code reading it also had a pivot sign bug (rotation centre mirrored). Replaced by a 2D compositor with the same
   manifest: ~0.5 s per 24-frame scene in tests. **When to reconsider Blender:** real 3D, rigged characters or
   camera moves with perspective. Keep the manifest contract so a Blender (or other) renderer can be added as a second
   backend.
3. **Style transfer is text-first.** A vision model reads the reference once; all later steps use the text guide. Cheap,
   provider-agnostic. Limit: it describes style, it does not condition image generation on the picture (FLUX schnell via
   REST has no image conditioning). Pixel-faithful style transfer needs a provider with reference/IP-adapter support.
4. **Review gate is configurable.** `manual` (default, human approves in `/approvals`) or `auto` (end-to-end automation;
   humans can still add `rejected`/`changes_requested`, which are never overridden).
5. **CLI before web orchestration**: proves the pipeline cheaply; the same sequence moves server-side next.

## 6. Alignment verdict (code vs goal)
| Goal item | Before review | Now |
|---|---|---|
| Prompt → brief/script/storyboard/art direction | ✅ but storyboard ignored the script | ✅ storyboard now uses the latest script |
| Reference image sets art style | ❌ no image input anywhere | 🟡 vision step + `visual_style` carry-over |
| Character + environment assets | 🟡 multi-view character *sheet* only (not usable as a layer) | ✅ separate puppet image + cutout; sheet kept for reference |
| Voice | 🟡 one global voice, no CLI/UI flow | 🟡 narration per shot; **no per-character voice pack yet** |
| Animation | 🟡 Blender worker (heavy, pivot bug, never verified headless) | ✅ compositor, tested |
| Single prompt → video | ❌ 20+ manual Swagger calls | ✅ `tools/studio.py run` |
| Automation without humans | ❌ every asset needed manual approval | ✅ `APPROVAL_MODE=auto` / `--auto-approve` |
| Runs from a clean checkout | ❌ no bucket, n8n crash, no `.env.example`, timeouts regression | ✅ fixed, see RUNNING.md §6 |

## 7. Known gaps (honest list)
- Motion is a template (Ken-Burns + sway), no Animation Director agent; one hero per run, not placed by shot content.
- No music/SFX stage, no subtitles burn-in; narration only.
- Character consistency across images unsolved with API-only providers.
- Render/episode endpoints are synchronous HTTP (up to 15–30 min); no queue, no progress, no resume inside a run.
- No Alembic, no auth, no CI; 10 pre-existing React lint errors in `apps/web`.
- Vision call shape and real Gemini/Cloudflare output quality were **not** exercised (no keys in review).
