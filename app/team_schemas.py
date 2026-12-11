import json
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_CUSTOMIZATION_BYTES = 200_000  # layers JSON


class Trimmed(BaseModel):
    """Spaces are trimmed and an empty text becomes null."""

    model_config = ConfigDict(str_strip_whitespace=True)

    @field_validator("*", mode="before")
    @classmethod
    def empty_is_null(cls, value):
        if isinstance(value, str) and not value.strip():
            return None
        return value


# ---------- teams ----------

class TeamFields(Trimmed):
    state: str | None = Field(default=None, max_length=100)
    conference: str | None = Field(default=None, max_length=100)
    district: str | None = Field(default=None, max_length=100)
    school: str | None = Field(default=None, max_length=150)
    grade_id: int | None = Field(default=None, ge=1)  # chosen from GET /grades


class TeamCreate(TeamFields):
    # creator_id is not accepted: it always comes from the login token
    team_name: str = Field(min_length=1, max_length=150)


class TeamUpdate(TeamFields):
    """Send only the fields you want to change."""

    team_name: str | None = Field(default=None, min_length=1, max_length=150)


# ---------- players ----------

class PlayerFields(Trimmed):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    jersey_number: int = Field(ge=0, le=99)
    jersey_size: str = Field(min_length=1, max_length=10)
    pant_size: str = Field(min_length=1, max_length=10)
    sock_size: str = Field(min_length=1, max_length=10)


class PlayerCreate(PlayerFields):
    pass


class PlayerUpdate(Trimmed):
    """Send only the fields you want to change."""

    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    jersey_number: int | None = Field(default=None, ge=0, le=99)
    jersey_size: str | None = Field(default=None, min_length=1, max_length=10)
    pant_size: str | None = Field(default=None, min_length=1, max_length=10)
    sock_size: str | None = Field(default=None, min_length=1, max_length=10)


class PlayerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    team_id: int
    first_name: str
    last_name: str
    jersey_number: int
    jersey_size: str
    pant_size: str
    sock_size: str
    is_verified: bool
    verified_at: datetime | None
    is_claimed: bool
    claimed_by_name: str | None


# ---------- uniform designs ----------

def check_customization_size(value):
    if value is not None and len(json.dumps(value)) > MAX_CUSTOMIZATION_BYTES:
        raise ValueError("Customization is too large")
    return value


class DesignFields(Trimmed):
    jersey_color: str | None = Field(default=None, max_length=30)
    pant_color: str | None = Field(default=None, max_length=30)
    sock_color: str | None = Field(default=None, max_length=30)
    number_color: str | None = Field(default=None, max_length=30)
    sport_id: int | None = Field(default=None, ge=1)
    customization: dict | list | None = None  # the customizer's layers JSON, stored as sent
    layers_version: int | None = Field(default=None, ge=1, le=1000)

    @field_validator("customization")
    @classmethod
    def size_limit(cls, value):
        return check_customization_size(value)


class DesignCreate(DesignFields):
    design_name: str = Field(min_length=1, max_length=100)


class DesignUpdate(DesignFields):
    """Send only the fields you want to change."""

    design_name: str | None = Field(default=None, min_length=1, max_length=100)


class DesignOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    team_id: int
    creator_id: int | None
    design_name: str
    sport_id: int | None
    sport_name: str | None
    jersey_color: str | None
    pant_color: str | None
    sock_color: str | None
    number_color: str | None
    layers_version: int
    customization: dict | list
    preview_front_url: str | None
    preview_back_url: str | None
    created_at: datetime
    updated_at: datetime


class TeamOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    creator_id: int
    team_code: str
    team_name: str
    state: str | None
    conference: str | None
    district: str | None
    school: str | None
    grade_id: int | None
    grade_name: str | None
    created_at: datetime
    player_count: int
    verified_count: int
    players: list[PlayerOut]
    uniforms: list[DesignOut]


# ---------- sports and assets ----------

class UniformTypeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    is_pack: bool
    is_active: bool
    sort_order: int


class UniformProductTypeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    is_active: bool
    sort_order: int


class UniformItemOut(BaseModel):
    """One product of a uniform. A pack item has front / back photos, any other item has home / away photos."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    sport_uniform_id: int
    uniform_product_name: str
    uniform_product_type_id: int | None
    uniform_product_type_name: str | None
    sort_order: int
    front_photo_url: str | None
    back_photo_url: str | None
    home_front_photo_url: str | None
    home_back_photo_url: str | None
    away_front_photo_url: str | None
    away_back_photo_url: str | None


class SportUniformOut(BaseModel):
    """A uniform (name + type + sport) with its products. A pack also has uniform_pack_main_photo_url."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    sport_id: int
    uniform_name: str
    uniform_type_id: int
    uniform_type_name: str
    is_pack: bool
    uniform_pack_main_photo_url: str | None
    home_front_photo_url: str | None  # not a pack: the home / away photos (same as in items[0]); null for a pack
    home_back_photo_url: str | None
    away_front_photo_url: str | None
    away_back_photo_url: str | None
    is_active: bool
    sort_order: int
    items: list[UniformItemOut]


class SportOut(BaseModel):
    """A sport with its uniforms, and the uniforms with their products and photos."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    photo_url: str | None
    is_active: bool
    sort_order: int
    uniforms: list[SportUniformOut] = []


class AssetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    team_id: int
    kind: str
    original_name: str
    file_url: str | None
    size_bytes: int
    created_at: datetime


class ClaimIn(BaseModel):
    player_id: int


class VerifyIn(BaseModel):
    is_verified: bool


# ---------- grades ----------

class GradeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class GradeSummary(BaseModel):
    """One grade of the coach: how many teams and how many players are inside it."""

    grade_id: int
    grade_name: str
    team_count: int
    player_count: int


class TeamBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    team_name: str
    team_code: str
    state: str | None
    conference: str | None
    district: str | None
    school: str | None
    grade_id: int | None
    grade_name: str | None
    player_count: int
    verified_count: int
    created_at: datetime


class GradeTeams(GradeSummary):
    teams: list[TeamBrief]
