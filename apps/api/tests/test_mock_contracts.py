"""The offline mock providers must satisfy the SAME validators as production output.

If a schema or parser changes (e.g. stricter storyboard rules), these tests fail and show
that the mock - and therefore the dry-run pipeline - needs updating too.
"""

import asyncio
import types

from app.schemas import CreativeBriefCreate
from app.services.ai.art_director import parse_art_direction
from app.services.ai.creative_director import build_creative_director_prompt, parse_creative_brief
from app.services.ai.providers.mock_provider import MockProvider
from app.services.ai.script_editor import build_script_prompt, parse_script
from app.services.ai.storyboard import build_storyboard_prompt, parse_storyboard
from app.services.images.base import detect_image_type
from app.services.images.providers.mock import draw


def run(prompt: str) -> str:
    return asyncio.run(MockProvider().generate(prompt))


def make_brief(duration: int = 45):
    payload = CreativeBriefCreate(idea="Horror kamishibai di desa malam", duration_seconds=duration, language="id")
    text = run(build_creative_director_prompt(payload))
    content = parse_creative_brief(text, duration)
    brief = types.SimpleNamespace(id="b1", title=content.title, input_idea=payload.idea,
                                  content=content.model_dump(mode="json"))
    return brief, duration


def test_brief_script_storyboard_chain_validates():
    brief, duration = make_brief()
    script = parse_script(run(build_script_prompt(brief)), duration)
    revision = types.SimpleNamespace(revision_number=1, content=script.model_dump(mode="json"))
    storyboard = parse_storyboard(run(build_storyboard_prompt(brief, revision)), duration)
    assert sum(s.duration_seconds for s in storyboard.shots) == duration
    assert [s.shot_number for s in storyboard.shots] == list(range(1, len(storyboard.shots) + 1))


def test_storyboard_uses_script_dialogue():
    brief, duration = make_brief(20)
    script = parse_script(run(build_script_prompt(brief)), duration)
    revision = types.SimpleNamespace(revision_number=1, content=script.model_dump(mode="json"))
    prompt = build_storyboard_prompt(brief, revision)
    assert "latest_script" in prompt and script.scenes[0].dialogue[0].line in prompt


def test_art_direction_validates():
    brief, _ = make_brief()
    prompt = "Art Director for a studio\nPROJECT SOURCE DATA:\n" + __import__("json").dumps(
        {"creative_brief": {"content": brief.content}}
    )
    art = parse_art_direction(run(prompt))
    assert art.characters and len(art.continuity_rules) >= 3


def test_mock_image_is_valid_png():
    assert detect_image_type(draw("a dark village")) == "image/png"
