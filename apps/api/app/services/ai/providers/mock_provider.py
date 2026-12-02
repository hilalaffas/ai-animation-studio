"""Offline text provider for plumbing tests (AI_PROVIDER=mock). Costs no quota.

It recognises which production role is asking (Creative Director, Story Editor, Storyboard
Director, Art Director) from the prompt and returns schema-valid placeholder JSON built
from the data embedded in that prompt. Quality is intentionally trivial: it exists to prove
the pipeline wiring, not to write stories.
"""

import json
from collections import deque

from app.services.ai.base import AIResult, AIUsage

def _first_json(prompt: str, marker: str):
    index = prompt.find(marker)
    if index < 0:
        return None
    start = prompt.find("{", index)
    if start < 0:
        return None
    try:
        return json.JSONDecoder().raw_decode(prompt[start:])[0]
    except json.JSONDecodeError:
        return None


def _find(obj, key):
    """Breadth-first search so the shallowest match (the brief's own field) wins."""
    queue = deque([obj])
    while queue:
        item = queue.popleft()
        if isinstance(item, dict):
            if key in item:
                return item[key]
            queue.extend(item.values())
        elif isinstance(item, list):
            queue.extend(item)
    return None


def _split(total: int, parts: int) -> list[int]:
    parts = max(1, min(parts, total))
    base, extra = divmod(total, parts)
    return [base + (1 if i < extra else 0) for i in range(parts)]


def _brief(prompt: str) -> str:
    req = _first_json(prompt, "<requirements>") or {}
    duration = int(req.get("duration_seconds", 60))
    idea = str(req.get("idea", "A short story"))
    lang = req.get("language", "id")
    style = req.get("visual_style", "bebas")
    beats = [
        ("Opening", "Introduce the world and the hero."),
        ("Incident", "Something unsettling disturbs the calm."),
        ("Climax", "The hero confronts the threat."),
        ("Ending", "A quiet, lingering aftermath."),
    ]
    durations = _split(duration, len(beats))
    return json.dumps({
        "title": idea[:60], "logline": idea[:200], "genre": ["Horror"], "theme": "Fear of the unknown",
        "target_audience": req.get("target_audience", "umum"), "duration_seconds": duration,
        "visual_style": style if style != "bebas" else "Kamishibai papercut, limited animation",
        "color_palette": ["Midnight blue", "Blood red", "Bone white"],
        "lighting_direction": "Low-key, single lantern light", "atmosphere": "Dark and uneasy",
        "premise": idea, "synopsis": idea, "setting": "A quiet village at night",
        "characters": [{"name": "Aska", "role": "Protagonist", "visual_description": "Small child in a red hooded coat",
                        "personality": "Curious", "motivation": "Find the source of the sound"}],
        "narrative_beats": [{"name": n, "description": d, "duration_seconds": s}
                            for (n, d), s in zip(beats, durations)],
        "ending": "The lantern goes out.", "audio_direction": "Wind, distant bell, sparse drone",
        "production_notes": [f"language={lang}", "mock output"],
    })


def _script(prompt: str) -> str:
    data = _first_json(prompt, "CREATIVE BRIEF") or {}
    duration = int(_find(data, "duration_seconds") or 60)
    chars = _find(data, "characters") or [{"name": "Aska"}]
    name = chars[0].get("name", "Aska")
    scenes = []
    for i, secs in enumerate(_split(duration, 4), start=1):
        scenes.append({"scene_number": i, "heading": "EXT.", "location": "Village path", "time_of_day": "NIGHT",
                       "duration_seconds": secs, "action": f"Mock scene {i}: {name} walks through the dark.",
                       "dialogue": [{"character": name, "parenthetical": None, "line": f"Siapa di sana? (adegan {i})"}],
                       "transition": "CUT TO:"})
    return json.dumps({"title": str(_find(data, "title") or "Mock script"), "logline": "Mock logline",
                       "language": "id", "total_duration_seconds": duration, "scenes": scenes})


def _storyboard(prompt: str) -> str:
    data = _first_json(prompt, "CREATIVE BRIEF (JSON DATA)") or {}
    brief = data.get("creative_brief", {})
    duration = int(brief.get("duration_seconds", 60))
    script = (data.get("latest_script") or {}).get("content", {})
    scenes = script.get("scenes") or []
    texts = []
    for scene in scenes:
        lines = scene.get("dialogue") or []
        texts.append(lines[0]["line"] if lines else scene.get("action", ""))
    n = len(texts) or 4
    shots = []
    for i, secs in enumerate(_split(duration, n), start=1):
        narration = texts[i - 1] if texts else f"Narasi adegan {i}."
        shots.append({
            "shot_number": i, "narrative_beat": f"Beat {i}", "duration_seconds": secs, "shot_size": "Wide shot",
            "camera_angle": "Eye level", "camera_movement": "Slow push in",
            "visual_description": "A dark village street under a thin moon, paper-cut layers.",
            "character_action": "Aska stands still holding a lantern.", "dialogue": "", "narration": narration,
            "sound_design": "Wind and distant bell", "image_prompt": "papercut kamishibai dark village night, flat layers",
            "video_prompt": "slow push in, limited animation", "transition_to_next": "Cut to the next shot"})
    return json.dumps({"title": str(brief.get("title", "Mock storyboard")), "aspect_ratio": "16:9",
                       "visual_style": str(brief.get("visual_style", "papercut")),
                       "total_duration_seconds": duration, "shots": shots})


def _art(prompt: str) -> str:
    data = _first_json(prompt, "PROJECT SOURCE DATA") or {}
    chars = _find(data, "characters") or [{"name": "Aska"}]
    return json.dumps({
        "title": "Mock visual direction", "visual_style": "Kamishibai papercut",
        "style_summary": "Flat layered paper cutouts with rough edges and limited motion.",
        "color_palette": [{"name": "Midnight blue", "hex": "#18243A", "usage": "Night"},
                          {"name": "Blood red", "hex": "#8B1A1A", "usage": "Accents"},
                          {"name": "Bone white", "hex": "#E8E2D0", "usage": "Highlights"}],
        "linework_and_shapes": "Hard paper edges, torn contours", "lighting_and_atmosphere": "Low-key lantern light",
        "environment_direction": "Layered village silhouettes", "camera_language": "Static frames, slow pans",
        "characters": [{"name": c.get("name", "Aska"), "role": c.get("role", "Role"), "silhouette": "Small, hooded",
                        "distinguishing_features": ["Red hood", "Lantern"], "costume_and_materials": "Paper coat",
                        "expression_language": "Wide, still eyes"} for c in chars],
        "continuity_rules": ["Same red hood", "Same lantern", "Same paper texture"],
        "avoid": ["Photorealism", "Smooth 3D shading", "Bright cheerful colours"],
        "master_image_prompt": "papercut kamishibai, dark village night, red hooded child with lantern"})


class MockProvider:
    async def generate(self, prompt: str) -> str:
        return (await self.generate_with_usage(prompt)).text

    async def generate_with_usage(self, prompt: str, images=None) -> AIResult:
        if "Creative Director" in prompt:
            text = _brief(prompt)
        elif "Story Editor" in prompt:
            text = _script(prompt)
        elif "Storyboard Director" in prompt:
            text = _storyboard(prompt)
        elif "Art Director" in prompt:
            text = _art(prompt)
        elif "Style Analyst" in prompt:
            text = ("Mock style guide: flat papercut layers, rough torn edges, muted dark palette, "
                    "limited animation, strong shadow contrast.")
        else:
            text = "mock response"
        usage = AIUsage(provider="mock", model="mock-v1", duration_ms=1, status="success",
                        input_tokens=0, output_tokens=0, total_tokens=0)
        return AIResult(text=text, usage=usage, attempts=(usage,))
