import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


Vector2 = tuple[float, float]
Vector3 = tuple[float, float, float]


class AnimationKeyframe(BaseModel):
    frame: int = Field(ge=1, le=900)
    position: Vector3 = (0.0, 0.0, 0.0)
    rotation_degrees: Vector3 = (0.0, 0.0, 0.0)
    scale: Vector3 = (1.0, 1.0, 1.0)

    @model_validator(mode="after")
    def validate_scale(self):
        if any(value <= 0 or value > 20 for value in self.scale):
            raise ValueError("Scale values must be greater than 0 and at most 20.")
        return self


class AnimationLayer(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9 _.-]+$")
    asset_id: uuid.UUID
    parent: str | None = Field(default=None, max_length=80)
    depth: int = Field(default=0, ge=-50, le=50)
    height_units: float = Field(default=3.0, gt=0, le=16)
    pivot: Vector2 = (0.5, 0.5)
    # True: make a flat (white/green/grey) generated backdrop transparent. Use it for
    # character/prop images produced by an image model on a plain background.
    cutout: bool = False
    # True: scale the layer so it always covers the whole frame (use for backgrounds whose
    # aspect ratio may differ from the video). ``height_units`` is then ignored.
    cover: bool = False
    keyframes: list[AnimationKeyframe] = Field(min_length=1, max_length=120)

    @model_validator(mode="after")
    def validate_pivot_and_frames(self):
        if any(value < 0 or value > 1 for value in self.pivot):
            raise ValueError("Pivot coordinates must be between 0 and 1.")
        frames = [keyframe.frame for keyframe in self.keyframes]
        if len(frames) != len(set(frames)):
            raise ValueError("A layer cannot contain duplicate keyframe numbers.")
        return self


class AnimationJobCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    width: int = Field(default=640, ge=320, le=1920)
    height: int = Field(default=360, ge=240, le=1080)
    fps: int = Field(default=24, ge=12, le=30)
    duration_frames: int = Field(ge=2, le=900)
    layers: list[AnimationLayer] = Field(min_length=1, max_length=30)
    audio_asset_id: uuid.UUID | None = None
    background_color: str = Field(default="#000000", pattern=r"^#[0-9A-Fa-f]{6}$")
    # Hold every pose for N frames: 2 or 3 gives the classic limited-animation / papercut feel.
    animate_on: int = Field(default=1, ge=1, le=12)

    @model_validator(mode="after")
    def validate_scene(self):
        if self.width % 2 or self.height % 2:
            raise ValueError("Render width and height must be even numbers for H.264 output.")
        names = [layer.name for layer in self.layers]
        if len(names) != len(set(names)):
            raise ValueError("Layer names must be unique.")
        name_set = set(names)
        layer_by_name = {layer.name: layer for layer in self.layers}
        for layer in self.layers:
            if layer.parent and layer.parent not in name_set:
                raise ValueError(f"Parent layer '{layer.parent}' does not exist.")
            if any(keyframe.frame > self.duration_frames for keyframe in layer.keyframes):
                raise ValueError(f"Layer '{layer.name}' has a keyframe after the scene end.")

        for layer in self.layers:
            visited: set[str] = set()
            current = layer
            while current.parent:
                if current.name in visited:
                    raise ValueError("Layer parent relationships cannot contain cycles.")
                visited.add(current.name)
                current = layer_by_name[current.parent]

        if not any(len(layer.keyframes) > 1 for layer in self.layers):
            raise ValueError("At least one layer needs two or more keyframes to animate the scene.")
        return self


class AnimationJobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    title: str
    status: Literal["queued", "running", "completed", "failed"]
    manifest: AnimationJobCreate
    output_asset_id: uuid.UUID | None
    error_message: str | None
    attempt_count: int
    render_duration_ms: int | None
    created_at: datetime
    updated_at: datetime


class AnimationCheckpointRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    animation_job_id: uuid.UUID
    event_type: str
    details: dict[str, Any]
    created_at: datetime


class AnimationQCReportRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    animation_job_id: uuid.UUID
    asset_id: uuid.UUID
    status: Literal["passed", "failed"]
    checks: list[dict[str, Any]]
    created_at: datetime
