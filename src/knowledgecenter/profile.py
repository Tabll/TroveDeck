"""Self-service profile changes, restricted to the owner's web session."""

import unicodedata
from typing import Literal

from pydantic import Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .actions import Input, action
from .common import Problem, audit, fields
from .models import User


class ProfileUpdate(Input):
    expected_version: int = Field(ge=1)
    username: str = Field(min_length=1, max_length=80)
    display_name: str = Field(max_length=80)
    avatar_icon: Literal[
        "user",
        "cat",
        "bird",
        "rabbit",
        "leaf",
        "flower",
        "sun",
        "moon",
        "mountain",
        "coffee",
        "book",
        "sparkles",
    ]
    avatar_color: Literal["sage", "blue", "rose", "amber", "violet", "slate"]

    @field_validator("username")
    @classmethod
    def valid_username(cls, value):
        if not all(char.isalnum() or char in "._-" for char in value):
            raise ValueError("用户名仅支持字母、数字、中文及 . _ -")
        return value

    @field_validator("display_name")
    @classmethod
    def visible_name(cls, value):
        if any(unicodedata.category(char).startswith("C") for char in value):
            raise ValueError("显示名称不能包含控制字符或不可见字符")
        return value


def profile_fields(user):
    return {
        "user_id": user.id,
        **fields(user, "username", "display_name", "avatar_icon", "avatar_color", "profile_version"),
    }


@action("profile_update", ProfileUpdate, "profile:write", write=True, mcp=False)
def update_profile(db, actor, data):
    actor.human()
    user = db.scalar(select(User).where(User.id == actor.user_id).with_for_update())
    if user.profile_version != data.expected_version:
        raise Problem(
            "version_conflict",
            "个人资料已在其他页面更新，请重新载入后再修改",
            409,
            current_version=user.profile_version,
        )
    if db.scalar(select(User.id).where(User.username == data.username, User.id != user.id)):
        raise Problem("username_taken", "此用户名已被使用，请换一个", 409)
    values = data.model_dump(exclude={"expected_version"})
    changed = [name for name, value in values.items() if getattr(user, name) != value]
    if changed:
        try:
            # The unique constraint also arbitrates simultaneous renames by different users.
            with db.begin_nested():
                for name, value in values.items():
                    setattr(user, name, value)
                user.profile_version += 1
                db.flush()
        except IntegrityError:
            raise Problem("username_taken", "此用户名已被使用，请换一个", 409) from None
        audit(db, actor, "user.profile_updated", user.id, fields=changed)
    return profile_fields(user)
