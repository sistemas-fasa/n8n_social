"""End-to-end tracking test: real app, n8n webhooks mocked at httpx.post."""

import re
from collections.abc import Generator
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.db import Base, get_session
from app.main import app
from app.models.social import (
    SocialAsset,
    SocialMetricSnapshot,
    SocialMetricWindow,
    SocialPost,
    SocialPostChannel,
)

PUBLISHED_AT = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
SECRET = "e2e-metrics-secret"
INSTAGRAM_WEBHOOK_URL = "https://n8n.example.test/webhook/metrics/instagram"
FACEBOOK_WEBHOOK_URL = "https://n8n.example.test/webhook/metrics/facebook"

PIECE_ID = "FASA-E2E-0001"
INSTAGRAM_MEDIA_ID = "17890000000000001"
FACEBOOK_POST_ID = "200000000000001_100000000000001"
FACEBOOK_VIDEO_ID = "900000000000001"

WINDOW_HOURS = (24, 72, 168)

# Views expected in tracking for each platform/window. None means the n8n
# response omits the insight, so tracking must expose a null value.
EXPECTED_VIEWS = {
    ("instagram", 24): 1500,
    ("instagram", 72): 0,
    ("instagram", 168): None,
    ("facebook", 24): 0,
    ("facebook", 72): 3200,
    ("facebook", 168): None,
}
INSTAGRAM_LIKES = {24: 12, 72: 0, 168: 7}
FACEBOOK_REACTIONS = {24: 0, 72: 21, 168: 4}


def published_payload() -> dict:
    return {
        "status": "PUBLISHED",
        "piece_id": PIECE_ID,
        "media_type": "video",
        "image_url": None,
        "video_url": "https://static.example.test/fasa/e2e-video.mp4",
        "instagram_status": "PUBLISHED",
        "instagram_media_id": INSTAGRAM_MEDIA_ID,
        "facebook_status": "PUBLISHED",
        "facebook_post_id": FACEBOOK_POST_ID,
        "facebook_photo_id": None,
        "facebook_video_id": FACEBOOK_VIDEO_ID,
        "published_at": PUBLISHED_AT.isoformat().replace("+00:00", "Z"),
    }


def window_hours_from_request(payload: dict) -> int:
    match = re.search(r"-(\d+)h-", payload["request_id"])
    assert match is not None, payload["request_id"]
    return int(match.group(1))


def measured_response(payload: dict) -> dict:
    """Operational n8n response with the real Meta field names."""

    platform = payload["platform"]
    hours = window_hours_from_request(payload)
    views = EXPECTED_VIEWS[(platform, hours)]

    if platform == "instagram":
        insights = {"reach": 100, "saved": 1}
        if views is not None:
            insights["views"] = views
        return {
            "status": "MEASURED",
            "platform": "instagram",
            "social_post_channel_id": payload["social_post_channel_id"],
            "media_id": INSTAGRAM_MEDIA_ID,
            "permalink": "https://www.instagram.com/p/e2e/",
            "like_count": INSTAGRAM_LIKES[hours],
            "comments_count": 2,
            "insights": insights,
            "raw": {"data": [{"name": "views", "values": [{"value": views}]}]},
        }

    insights = {"raw": {"data": []}}
    if views is not None:
        insights["post_media_view"] = views
    return {
        "status": "MEASURED",
        "platform": "facebook",
        "social_post_channel_id": payload["social_post_channel_id"],
        "target_id": FACEBOOK_POST_ID,
        "permalink": "https://www.facebook.com/e2e/posts/1",
        "reactions_count": FACEBOOK_REACTIONS[hours],
        "comments_count": 1,
        "shares_count": 0,
        "insights": insights,
        "raw": {"data": []},
    }


@pytest.fixture()
def e2e_client(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[TestClient, sessionmaker, list[dict], dict], None, None]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_session() -> Generator[Session, None, None]:
        with TestingSessionLocal() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session

    # Ensure the secret and the sender come from settings, not leaked state.
    monkeypatch.delattr(app.state, "metrics_collect_secret", raising=False)
    monkeypatch.delattr(app.state, "metrics_webhook_sender", raising=False)

    settings = get_settings()
    monkeypatch.setattr(settings, "metrics_collect_secret", SECRET)
    monkeypatch.setattr(settings, "n8n_instagram_metrics_webhook_url", INSTAGRAM_WEBHOOK_URL)
    monkeypatch.setattr(settings, "n8n_facebook_metrics_webhook_url", FACEBOOK_WEBHOOK_URL)

    clock = {"now": PUBLISHED_AT}
    monkeypatch.setattr(app.state, "metrics_now", lambda: clock["now"], raising=False)

    calls: list[dict] = []

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append({"url": url, "payload": json, "headers": headers, "timeout": timeout})
        return httpx.Response(200, json=measured_response(json))

    try:
        with TestClient(app) as client:
            monkeypatch.setattr(httpx, "post", fake_post)
            yield client, TestingSessionLocal, calls, clock
    finally:
        app.dependency_overrides.pop(get_session, None)
        engine.dispose()


def test_published_video_tracking_e2e(
    e2e_client: tuple[TestClient, sessionmaker, list[dict], dict],
) -> None:
    client, TestingSessionLocal, calls, clock = e2e_client
    headers = {"X-Metrics-Secret": SECRET}

    first = client.post("/metrics/published", json=published_payload(), headers=headers)
    assert first.status_code == 200, first.text
    repeated = client.post("/metrics/published", json=published_payload(), headers=headers)
    assert repeated.status_code == 200, repeated.text

    first_body = first.json()
    repeated_body = repeated.json()
    assert {channel["platform"] for channel in first_body["channels"]} == {
        "instagram",
        "facebook",
    }
    assert all(channel["created"] for channel in first_body["channels"])
    assert repeated_body["post_created"] is False
    assert repeated_body["asset_created"] is False
    assert all(channel["created"] is False for channel in repeated_body["channels"])
    assert {channel["channel_id"] for channel in first_body["channels"]} == {
        channel["channel_id"] for channel in repeated_body["channels"]
    }

    for hours in WINDOW_HOURS:
        clock["now"] = PUBLISHED_AT + timedelta(hours=hours)

        collected = client.post("/metrics/collect", headers=headers)
        assert collected.status_code == 200, collected.text
        summary = collected.json()
        assert summary["ok"] is True
        assert summary["claimed"] == 2
        assert summary["captured"] == 2
        assert summary["errors"] == 0
        assert summary["missed"] == 0

        collected_again = client.post("/metrics/collect", headers=headers)
        assert collected_again.status_code == 200, collected_again.text
        repeated_summary = collected_again.json()
        assert repeated_summary["ok"] is True
        assert repeated_summary["claimed"] == 0
        assert repeated_summary["captured"] == 0

    assert len(calls) == len(WINDOW_HOURS) * 2
    assert [call["url"] for call in calls].count(INSTAGRAM_WEBHOOK_URL) == len(WINDOW_HOURS)
    assert [call["url"] for call in calls].count(FACEBOOK_WEBHOOK_URL) == len(WINDOW_HOURS)
    instagram_payloads = [
        call["payload"] for call in calls if call["url"] == INSTAGRAM_WEBHOOK_URL
    ]
    facebook_payloads = [
        call["payload"] for call in calls if call["url"] == FACEBOOK_WEBHOOK_URL
    ]
    assert {payload["media_id"] for payload in instagram_payloads} == {INSTAGRAM_MEDIA_ID}
    assert {payload["post_id"] for payload in facebook_payloads} == {FACEBOOK_POST_ID}

    tracking = client.get("/metrics/tracking")
    assert tracking.status_code == 200, tracking.text
    rows = tracking.json()
    assert len(rows) == 2
    rows_by_platform = {row["platform"]: row for row in rows}
    assert set(rows_by_platform) == {"instagram", "facebook"}

    for platform, row in rows_by_platform.items():
        assert row["piece_id"] == PIECE_ID
        assert row["media_type"] == "video"
        assert [window["hours"] for window in row["windows"]] == list(WINDOW_HOURS)
        for window in row["windows"]:
            hours = window["hours"]
            assert window["status"] == "captured"
            assert window["views"] == EXPECTED_VIEWS[(platform, hours)]
            assert window["captured_at"] is not None

    with TestingSessionLocal() as session:
        assert session.scalar(select(func.count()).select_from(SocialPost)) == 1
        assert session.scalar(select(func.count()).select_from(SocialAsset)) == 1
        assert session.scalar(select(func.count()).select_from(SocialPostChannel)) == 2
        assert session.scalar(select(func.count()).select_from(SocialMetricWindow)) == 6
        assert session.scalar(select(func.count()).select_from(SocialMetricSnapshot)) == 6
        windows = session.scalars(select(SocialMetricWindow)).all()
        assert {window.hours for window in windows} == set(WINDOW_HOURS)
        assert all(window.status == "captured" for window in windows)
