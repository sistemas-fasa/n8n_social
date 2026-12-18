"""Import published results from the n8n/FASA scheduler.

The scheduler publishes to Meta and then reports the outcome here. The import
is idempotent: the same result can be retried without duplicating posts, assets
or channels, and already persisted Meta IDs are never overwritten.
"""

from __future__ import annotations

import hmac
import mimetypes
import os
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Annotated, Literal
from urllib.parse import unquote, urlparse

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db import get_session
from app.models.social import SocialAsset, SocialPost, SocialPostChannel

router = APIRouter(prefix="/metrics", tags=["metrics"])

METRICS_SECRET_HEADER = "X-Metrics-Secret"
INSTAGRAM = "instagram"
FACEBOOK = "facebook"


def _configured_metrics_secret(request: Request) -> str | None:
    if hasattr(request.app.state, "metrics_collect_secret"):
        configured = request.app.state.metrics_collect_secret
        if configured:
            return str(configured)
    configured = getattr(get_settings(), "metrics_collect_secret", None)
    if configured:
        return str(configured)
    return os.environ.get("METRICS_COLLECT_SECRET") or None


def require_metrics_secret(
    request: Request,
    x_metrics_secret: Annotated[str | None, Header(alias=METRICS_SECRET_HEADER)] = None,
) -> None:
    """Validate the shared n8n/backend metrics secret (same as /metrics/collect)."""

    expected = _configured_metrics_secret(request)
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Metrics collect secret is not configured",
        )

    provided = x_metrics_secret
    if not provided:
        authorization = request.headers.get("Authorization", "")
        if authorization.lower().startswith("bearer "):
            provided = authorization[7:]

    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid metrics collect secret",
        )


class PublishedMetricImport(BaseModel):
    status: Literal["PUBLISHED"]
    piece_id: str = Field(min_length=1, max_length=100)
    media_type: Literal["image", "video"]
    image_url: str | None = None
    video_url: str | None = None
    instagram_status: Literal["PUBLISHED", "SKIPPED"] = "SKIPPED"
    instagram_media_id: str | None = None
    facebook_status: Literal["PUBLISHED", "SKIPPED"] = "SKIPPED"
    facebook_post_id: str | None = None
    facebook_photo_id: str | None = None
    facebook_video_id: str | None = None
    published_at: datetime

    @field_validator("published_at")
    @classmethod
    def normalize_published_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("published_at must include a timezone")
        return value.astimezone(timezone.utc)


class ImportedChannel(BaseModel):
    platform: Literal["instagram", "facebook"]
    channel_id: int
    created: bool


class PublishedMetricImportRead(BaseModel):
    ok: bool = True
    piece_id: str
    social_post_id: int
    post_created: bool
    asset_id: int | None
    asset_created: bool
    channels: list[ImportedChannel]
    published_at: datetime


def _media_url(payload: PublishedMetricImport) -> str | None:
    if payload.media_type == "video":
        return payload.video_url or payload.image_url
    return payload.image_url or payload.video_url


def _asset_mime_type(url: str, media_type: str) -> str:
    guessed, _ = mimetypes.guess_type(urlparse(url).path)
    if guessed:
        return guessed
    return "image/jpeg" if media_type == "image" else "video/mp4"


def _asset_file_name(url: str, piece_id: str, media_type: str) -> str:
    name = unquote(PurePosixPath(urlparse(url).path).name)
    if name:
        return name[:255]
    suffix = ".jpg" if media_type == "image" else ".mp4"
    return f"{piece_id}{suffix}"[:255]


def _get_or_create_asset(session: Session, payload: PublishedMetricImport) -> tuple[SocialAsset | None, bool]:
    url = _media_url(payload)
    if not url:
        return None, False

    asset = session.scalar(
        select(SocialAsset).where(SocialAsset.public_url == url).order_by(SocialAsset.id).limit(1)
    )
    if asset is not None:
        return asset, False

    asset = SocialAsset(
        file_name=_asset_file_name(url, payload.piece_id, payload.media_type),
        public_url=url,
        mime_type=_asset_mime_type(url, payload.media_type),
    )
    session.add(asset)
    session.flush()
    return asset, True


def _get_or_create_post(session: Session, payload: PublishedMetricImport) -> tuple[SocialPost, bool]:
    post = session.scalar(select(SocialPost).where(SocialPost.piece_id == payload.piece_id))
    if post is not None:
        if post.status != "publicado":
            post.status = "publicado"
        return post, False

    post = SocialPost(
        piece_id=payload.piece_id,
        title=payload.piece_id,
        status="publicado",
    )
    session.add(post)
    session.flush()
    return post, True


def _channel_ids(platform: str, payload: PublishedMetricImport) -> dict[str, str | None]:
    if platform == INSTAGRAM:
        return {"meta_media_id": payload.instagram_media_id}
    return {
        "meta_media_id": payload.facebook_video_id,
        "meta_post_id": payload.facebook_post_id,
        "meta_photo_id": payload.facebook_photo_id,
    }


def _upsert_channel(
    session: Session,
    post: SocialPost,
    platform: str,
    payload: PublishedMetricImport,
    raw_payload: dict,
) -> tuple[SocialPostChannel, bool]:
    channel = session.scalar(
        select(SocialPostChannel)
        .where(
            SocialPostChannel.social_post_id == post.id,
            SocialPostChannel.platform == platform,
        )
        .order_by(SocialPostChannel.id)
        .limit(1)
    )
    created = channel is None
    if channel is None:
        channel = SocialPostChannel(
            social_post_id=post.id,
            platform=platform,
            status="publicado",
        )
        session.add(channel)

    if channel.published_at is None:
        channel.published_at = payload.published_at

    for attribute, value in _channel_ids(platform, payload).items():
        if value and not getattr(channel, attribute):
            setattr(channel, attribute, value)

    if channel.status != "publicado":
        channel.status = "publicado"

    if channel.raw_publish_response is None:
        channel.raw_publish_response = raw_payload

    session.flush()
    return channel, created


@router.post(
    "/published",
    response_model=PublishedMetricImportRead,
    dependencies=[Depends(require_metrics_secret)],
)
def import_published_result(
    payload: PublishedMetricImport,
    session: Session = Depends(get_session),
) -> PublishedMetricImportRead:
    post, post_created = _get_or_create_post(session, payload)

    if post.asset_id is not None:
        asset = session.get(SocialAsset, post.asset_id)
        asset_created = False
    else:
        asset, asset_created = _get_or_create_asset(session, payload)
        if asset is not None:
            post.asset_id = asset.id

    raw_payload = payload.model_dump(mode="json")
    channels: list[ImportedChannel] = []
    if payload.instagram_status == "PUBLISHED":
        channel, created = _upsert_channel(session, post, INSTAGRAM, payload, raw_payload)
        channels.append(ImportedChannel(platform=INSTAGRAM, channel_id=channel.id, created=created))
    if payload.facebook_status == "PUBLISHED":
        channel, created = _upsert_channel(session, post, FACEBOOK, payload, raw_payload)
        channels.append(ImportedChannel(platform=FACEBOOK, channel_id=channel.id, created=created))

    result = PublishedMetricImportRead(
        piece_id=payload.piece_id,
        social_post_id=post.id,
        post_created=post_created,
        asset_id=post.asset_id,
        asset_created=asset_created,
        channels=channels,
        published_at=payload.published_at,
    )
    session.commit()
    return result
