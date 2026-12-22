"""Private, bounded image attachments. Binary payloads never enter SSE or model logs."""

import base64
import hashlib
import warnings
from datetime import timedelta
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import delete, func, select

from .common import Problem, fields
from .db import transaction
from .models import AssistantImage, AssistantRun, User, now

MAX_UPLOAD = 5 * 1024 * 1024
MAX_IMAGE = 2 * 1024 * 1024
MAX_PIXELS = 20_000_000
MAX_PER_MESSAGE = 4
MAX_CONTEXT_IMAGES = 12
MAX_CONTEXT_BYTES = 16 * 1024 * 1024
DRAFT_TTL = timedelta(hours=24)


def normalize(raw):
    if not raw or len(raw) > MAX_UPLOAD:
        raise Problem("image_size", "每张图片需在 5 MiB 以内", 422)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw)) as source:
                if source.format not in {"PNG", "JPEG", "WEBP", "GIF"}:
                    raise Problem("image_format", "请选择 PNG、JPEG、WebP 或静态 GIF 图片", 422)
                if source.width * source.height > MAX_PIXELS:
                    raise Problem("image_dimensions", "图片最多 2000 万像素", 422)
                if getattr(source, "is_animated", False):
                    raise Problem("image_animation", "暂不支持动图，请先导出静态图片", 422)
                source.load()
                picture = ImageOps.exif_transpose(source).convert("RGBA")
                picture.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
                # New raster strips metadata, profiles, EXIF and any trailing file content.
                clean = Image.new("RGB", picture.size, "white")
                clean.paste(picture, mask=picture.getchannel("A"))
                output = BytesIO()
                clean.save(output, format="PNG")
                mime = "image/png"
                if output.tell() > MAX_IMAGE:
                    output = BytesIO()
                    clean.save(output, format="JPEG", quality=85, optimize=True)
                    mime = "image/jpeg"
                if output.tell() > MAX_IMAGE:
                    raise Problem("image_size", "图片压缩后仍然过大，请缩小后重试", 422)
                return output.getvalue(), mime, clean.width, clean.height
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        raise Problem("invalid_image", "图片已损坏或不是受支持的图片", 422) from None


def metadata(row):
    return {
        **fields(row, "id", "name", "mime", "width", "height", "size"),
        "url": f"/api/v1/assistant/images/{row.id}",
    }


def owned_image(db, owner_id, image_id, *, lock=False):
    query = select(AssistantImage).where(AssistantImage.id == image_id, AssistantImage.owner_id == owner_id)
    row = db.scalar(query.with_for_update() if lock else query)
    if not row or (row.run_id is None and row.created_at < now() - DRAFT_TTL):
        raise Problem("image_not_found", "图片不存在或草稿已过期，请重新添加", 404)
    return row


def save_image(actor, image_id, raw, name):
    content, mime, width, height = normalize(raw)
    source_hash = hashlib.sha256(raw).hexdigest()
    name = "".join(c for c in name.replace("\\", "/").split("/")[-1] if c.isprintable())[:160] or "图片"
    with transaction() as db:
        from .membership import active_account
        # Serializes draft quota, attachment claims and upload retries for this owner.
        user = db.get(User, actor.user_id, with_for_update=True)
        active_account(db, actor.user_id)
        old = db.get(AssistantImage, image_id)
        if old:
            if old.owner_id != actor.user_id:
                raise Problem("image_not_found", "图片不存在", 404)
            if old.source_hash != source_hash:
                raise Problem("idempotency_conflict", "图片上传标识已用于其他内容", 409)
            if old.run_id is None and old.created_at < now() - DRAFT_TTL:
                if storage_totals(db, user.id)["drafts"] >= 12:
                    raise Problem("image_draft_limit", "未发送的图片过多，请先移除草稿", 409)
                check_storage(db, user, len(content))
                old.created_at = now()
            return metadata(old)
        db.execute(
            delete(AssistantImage).where(
                AssistantImage.owner_id == actor.user_id,
                AssistantImage.run_id.is_(None),
                AssistantImage.created_at < now() - DRAFT_TTL,
            )
        )
        count = db.scalar(
            select(func.count())
            .select_from(AssistantImage)
            .where(AssistantImage.owner_id == actor.user_id, AssistantImage.run_id.is_(None))
        )
        if count >= 12:
            raise Problem("image_draft_limit", "未发送的图片过多，请先发送或移除草稿图片", 409)
        check_storage(db, user, len(content))
        row = AssistantImage(
            id=image_id,
            owner_id=actor.user_id,
            name=name,
            mime=mime,
            width=width,
            height=height,
            size=len(content),
            source_hash=source_hash,
            content=content,
        )
        db.add(row)
        db.flush()
        return metadata(row)


def storage_totals(db, owner_id):
    active = (AssistantImage.run_id.is_not(None)) | (AssistantImage.created_at >= now() - DRAFT_TTL)
    size, count, drafts = db.execute(select(func.coalesce(func.sum(AssistantImage.size), 0), func.count(),
        func.count().filter(AssistantImage.run_id.is_(None))).where(AssistantImage.owner_id == owner_id, active)).one()
    expired = db.scalar(select(func.coalesce(func.sum(AssistantImage.size), 0)).where(AssistantImage.owner_id == owner_id,
        AssistantImage.run_id.is_(None), AssistantImage.created_at < now() - DRAFT_TTL))
    return {"bytes": int(size), "count": count, "drafts": drafts, "expired_bytes": int(expired)}


def check_storage(db, user, size):
    from .membership import entitlement
    limit = entitlement(db, user)["limits"]["assistant_storage_bytes"]
    used = storage_totals(db, user.id)["bytes"]
    if limit is not None and used + size > limit:
        raise Problem("assistant_storage_quota", "助手附件空间不足，请清理草稿或删除不再需要的已归档对话", 409,
            used=used, limit=limit, required=size)


def attachment_storage(actor):
    from .membership import active_account, entitlement
    with transaction() as db:
        user = active_account(db, actor.user_id)
        drafts = db.scalars(select(AssistantImage).where(AssistantImage.owner_id == actor.user_id,
            AssistantImage.run_id.is_(None)).order_by(AssistantImage.created_at.desc()).limit(24))
        return {**storage_totals(db, actor.user_id), "limit": entitlement(db, user)["limits"]["assistant_storage_bytes"],
            "draft_items": [{**metadata(row), "expired": row.created_at < now() - DRAFT_TTL} for row in drafts]}


def delete_draft(actor, image_id):
    with transaction() as db:
        db.get(User, actor.user_id, with_for_update=True)
        row = db.scalar(
            select(AssistantImage)
            .where(AssistantImage.id == image_id, AssistantImage.owner_id == actor.user_id)
            .with_for_update()
        )
        if row is None:
            return {"removed": True}
        if row.run_id is not None:
            raise Problem("image_in_use", "已发送的图片随对话保留，不能作为草稿移除", 409)
        db.delete(row)
        return {"removed": True}


def claim_images(db, owner_id, image_ids, run_id):
    rows = [owned_image(db, owner_id, image_id, lock=True) for image_id in image_ids]
    if any(row.run_id is not None for row in rows):
        raise Problem("image_in_use", "图片已用于另一条消息，请重新添加", 409)
    for row in rows:
        row.run_id = run_id
    return [metadata(row) for row in rows]


def hydrate_history(db, run, history, *, supports_images):
    """Resolve only this conversation's attached images, and only in provider memory."""
    result, omitted = [], False
    for message in history:
        value = dict(message)
        references = value.pop("image_ids", [])
        if references and not supports_images:
            value["content"] = value.get("content", "") + "\n[此条历史消息含图片，当前模型不支持读取图片]"
            omitted = True
        elif references:
            value["images"] = []
            for image_id in references:
                row = owned_image(db, run.owner_id, image_id)
                original = db.get(AssistantRun, row.run_id) if row.run_id else None
                if not original or original.conversation_id != run.conversation_id:
                    raise Problem("image_not_found", "历史图片不属于此对话", 404)
                value["images"].append(
                    {"mime": row.mime, "data": base64.b64encode(row.content).decode("ascii"), "width": row.width, "height": row.height}
                )
        result.append(value)
    return result, omitted
