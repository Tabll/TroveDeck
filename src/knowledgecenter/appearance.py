"""Personal appearance settings, independent of identity and business data."""

from typing import Literal

from pydantic import Field, field_validator
from sqlalchemy import select

from .actions import Input, action
from .common import Problem, audit, fields
from .models import User


class ThemeUpdate(Input):
    expected_version: int = Field(ge=1)
    theme_color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$", max_length=7)
    # Omitted by older clients: retain the stored mode instead of resetting it.
    theme_mode: Literal["light", "dark", "system"] | None = None

    @field_validator("theme_mode")
    @classmethod
    def require_mode_when_supplied(cls, value):
        if value is None:
            raise ValueError("theme_mode must be light, dark or system")
        return value

    @field_validator("theme_color")
    @classmethod
    def normalize_color(cls, value):
        return value.lower()


def appearance_fields(user):
    return {"user_id": user.id, **fields(user, "theme_color", "theme_mode", "theme_version")}


@action("appearance_update", ThemeUpdate, "profile:write", write=True, mcp=False)
def update_appearance(db, actor, data):
    actor.human()
    user = db.scalar(select(User).where(User.id == actor.user_id).with_for_update())
    if user.theme_version != data.expected_version:
        raise Problem("version_conflict", "外观已在其他页面更新，请载入最新设置后再修改", 409)
    updates = {"theme_color": data.theme_color}
    if data.theme_mode is not None:
        updates["theme_mode"] = data.theme_mode
    changed = [name for name, value in updates.items() if getattr(user, name) != value]
    if changed:
        for name in changed:
            setattr(user, name, updates[name])
        user.theme_version += 1
        audit(db, actor, "user.appearance_updated", user.id, fields=changed)
    return appearance_fields(user)
