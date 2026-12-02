import uuid

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.art_direction_model import ArtDirection
from app.character_sheet_model import CharacterSheet
from app.models import CreativeBrief


def resolve_character(
    db: Session,
    *,
    project_id: uuid.UUID,
    art_direction_id: uuid.UUID,
    character_name: str,
) -> tuple[ArtDirection, dict]:
    direction = db.get(ArtDirection, art_direction_id)
    if direction is None:
        raise HTTPException(status_code=404, detail="Art direction not found.")

    brief = db.get(CreativeBrief, direction.creative_brief_id)
    if brief is None or brief.project_id != project_id:
        raise HTTPException(status_code=404, detail="Art direction not found in this project.")

    requested_name = character_name.strip()
    if not requested_name:
        raise HTTPException(status_code=422, detail="Character name must not be blank.")
    character = next(
        (
            item
            for item in direction.content.get("characters", [])
            if item.get("name", "").strip().casefold() == requested_name.casefold()
        ),
        None,
    )
    if character is None:
        raise HTTPException(
            status_code=422,
            detail="Character is not present in the selected art direction.",
        )
    return direction, character


def build_character_sheet_prompt(
    *,
    direction: ArtDirection,
    character: dict,
    additional_instructions: str | None = None,
) -> str:
    content = direction.content
    palette = ", ".join(
        f"{item.get('name', '')} {item.get('hex', '')}".strip()
        for item in content.get("color_palette", [])
    )
    features = "; ".join(character.get("distinguishing_features", []))
    sections = [
        f"Create a polished animation character reference sheet for {character['name']}.",
        f"Role: {character.get('role', '')}.",
        f"Visual style: {content.get('visual_style', '')}.",
        f"Silhouette and proportions: {character.get('silhouette', '')}.",
        f"Distinctive features: {features}.",
        f"Costume and materials: {character.get('costume_and_materials', '')}.",
        f"Expression language: {character.get('expression_language', '')}.",
        f"Color palette: {palette}.",
        f"Continuity rules: {'; '.join(content.get('continuity_rules', []))}.",
        "Show the same character in front, side, and back views plus a small set of clear facial expressions. "
        "Keep face, body proportions, costume details, and colors identical in every view. "
        "Use a clean neutral background, clear spacing, no captions, no labels, and no watermark.",
    ]
    if additional_instructions and additional_instructions.strip():
        sections.append(f"Additional direction: {additional_instructions.strip()}")
    return "\n".join(section for section in sections if section.rstrip(": ."))


def save_character_sheet(
    db: Session,
    *,
    project_id: uuid.UUID,
    art_direction_id: uuid.UUID,
    asset_id: uuid.UUID,
    character_name: str,
    source: str,
    provider: str | None,
    model: str | None,
    prompt: str | None,
) -> CharacterSheet:
    sheet = CharacterSheet(
        id=uuid.uuid4(),
        project_id=project_id,
        art_direction_id=art_direction_id,
        asset_id=asset_id,
        character_name=character_name.strip(),
        source=source,
        provider=provider,
        model=model,
        prompt=prompt,
    )
    db.add(sheet)
    return sheet
