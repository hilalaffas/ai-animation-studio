import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ArtDirectionColor(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    hex: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    usage: str = Field(min_length=1, max_length=240)


class CharacterVisualDirection(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    role: str = Field(min_length=1, max_length=160)
    silhouette: str = Field(min_length=1, max_length=500)
    distinguishing_features: list[str] = Field(min_length=2, max_length=8)
    costume_and_materials: str = Field(min_length=1, max_length=1000)
    expression_language: str = Field(min_length=1, max_length=500)


class ArtDirectionContent(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    visual_style: str = Field(min_length=1, max_length=300)
    style_summary: str = Field(min_length=1, max_length=2000)
    color_palette: list[ArtDirectionColor] = Field(min_length=3, max_length=8)
    linework_and_shapes: str = Field(min_length=1, max_length=1200)
    lighting_and_atmosphere: str = Field(min_length=1, max_length=1500)
    environment_direction: str = Field(min_length=1, max_length=1800)
    camera_language: str = Field(min_length=1, max_length=1200)
    characters: list[CharacterVisualDirection] = Field(min_length=1, max_length=20)
    continuity_rules: list[str] = Field(min_length=3, max_length=20)
    avoid: list[str] = Field(min_length=3, max_length=20)
    master_image_prompt: str = Field(min_length=1, max_length=3000)


class ArtDirectionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    creative_brief_id: uuid.UUID
    request_id: uuid.UUID
    title: str
    content: ArtDirectionContent
    provider: str
    model: str
    created_at: datetime
