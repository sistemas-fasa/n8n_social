from datetime import datetime

from pydantic import BaseModel


class TrackingWindow(BaseModel):
    hours: int
    due_at: datetime
    status: str
    captured_at: datetime | None
    views: int | None
    reach: int | None
    likes: int | None
    reactions: int | None
    comments: int | None
    shares: int | None
    saves: int | None
    engagements: int | None
    impressions: int | None


class TrackingRow(BaseModel):
    piece_id: str
    title: str
    platform: str
    media_type: str
    published_at: datetime
    permalink: str | None
    windows: list[TrackingWindow]


class CollectWindowResult(BaseModel):
    window_id: int
    channel_id: int
    hours: int
    status: str
    error: str | None = None


class CollectResponse(BaseModel):
    ok: bool
    claimed: int
    captured: int
    errors: int
    missed: int
    windows: list[CollectWindowResult]
