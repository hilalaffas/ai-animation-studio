import uuid

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class StoryboardShot(BaseModel):
    shot_number: int = Field(ge=1)
    narrative_beat: str = Field(min_length=1, max_length=160)
    duration_seconds: int = Field(ge=1, le=300)
    shot_size: str = Field(min_length=1, max_length=80)
    camera_angle: str = Field(min_length=1, max_length=120)
    camera_movement: str = Field(min_length=1, max_length=120)
    visual_description: str = Field(min_length=1, max_length=2000)
    character_action: str = Field(min_length=1, max_length=1500)
    dialogue: str = Field(default="", max_length=1000)
    narration: str = Field(default="", max_length=1000)
    sound_design: str = Field(min_length=1, max_length=1000)
    image_prompt: str = Field(min_length=1, max_length=3000)
    video_prompt: str = Field(min_length=1, max_length=3000)
    transition_to_next: str = Field(min_length=1, max_length=300)


class StoryboardContent(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    aspect_ratio: str = Field(min_length=1, max_length=20)
    visual_style: str = Field(min_length=1, max_length=500)
    total_duration_seconds: int = Field(ge=1, le=900)
    shots: list[StoryboardShot] = Field(min_length=1, max_length=200)


class StoryboardRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    creative_brief_id: uuid.UUID
    request_id: uuid.UUID
    title: str
    content: StoryboardContent
    provider: str
    model: str
    created_at: datetime
