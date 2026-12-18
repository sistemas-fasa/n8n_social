import json
from collections.abc import Generator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_session
from app.main import app
from app.models.social import (
    SocialAsset,
    SocialMetricSnapshot,
    SocialMetricWindow,
    SocialPost,
    SocialPostChannel,
)
from app.services.metrics import (
    MetricsWebhookResult,
    ensure_metric_windows,
)

NOW = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
MEASURED_AT = NOW + timedelta(seconds=5)
SECRET = "test-metrics-secret"
TRACKED_STATE_ATTRIBUTES = (
    "metrics_collect_secret",
    "metrics_late_tolerance_hours",
    "metrics_max_attempts",
    "metrics_claim_lease_minutes",
    "metrics_max_windows_per_run",
    "metrics_now",
    "metrics_webhook_sender",
)


@pytest.fixture()
def metrics_client() -> Generator[tuple[TestClient, Session], None, None]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()

    def override_get_session() -> Generator[Session, None, None]:
        yield session

    app.dependency_overrides[get_session] = override_get_session
    app.state.metrics_collect_secret = SECRET
    app.state.metrics_late_tolerance_hours = 24
    app.state.metrics_max_attempts = 3
    app.state.metrics_claim_lease_minutes = 15
    app.state.metrics_max_windows_per_run = 100
    app.state.metrics_now = lambda: NOW

    try:
        yield TestClient(app), session
    finally:
        app.dependency_overrides.clear()
        for attribute in TRACKED_STATE_ATTRIBUTES:
            if hasattr(app.state, attribute):
                delattr(app.state, attribute)
        session.close()


def seed_channel(
    session: Session,
    published_at: datetime | None,
    platform: str = "instagram",
    mime_type: str = "image/jpeg",
    piece_id: str = "FASA-0001",
    meta_media_id: str | None = "ig-media-1",
    meta_post_id: str | None = None,
    meta_photo_id: str | None = None,
) -> SocialPostChannel:
    asset = SocialAsset(
        file_name=f"{piece_id}.jpg",
        public_url=f"https://static.example.test/{piece_id}",
        mime_type=mime_type,
    )
    post = SocialPost(
        piece_id=piece_id,
        title=f"Pieza {piece_id}",
        asset=asset,
        status="publicado",
    )
    channel = SocialPostChannel(
        social_post=post,
        platform=platform,
        status="publicado",
        published_at=published_at,
        meta_media_id=meta_media_id if platform == "instagram" else None,
        meta_post_id=meta_post_id,
        meta_photo_id=meta_photo_id,
        permalink=f"https://social.example.test/{piece_id}/{platform}",
    )
    session.add(channel)
    session.commit()
    return channel


def ok_result(
    platform: str,
    payload: dict,
    metrics: dict | None = None,
    raw: object = None,
) -> MetricsWebhookResult:
    return MetricsWebhookResult(
        ok=True,
        payload={
            "ok": True,
            "platform": platform,
            "social_post_channel_id": payload["social_post_channel_id"],
            "measured_at": MEASURED_AT.isoformat().replace("+00:00", "Z"),
            "metrics": metrics
            if metrics is not None
            else {
                "views": 100,
                "reach": 80,
                "likes": 10,
                "reactions": None,
                "comments": 2,
                "shares": 1,
                "saves": 3,
                "engagements": 16,
                "impressions": 120,
            },
            "raw": raw if raw is not None else {"data": [{"metric": "views", "value": 100}]},
        },
    )


class FakeSender:
    def __init__(self, results: dict | None = None) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.results = results or {}

    def __call__(self, platform: str, payload: dict) -> MetricsWebhookResult:
        self.calls.append((platform, payload))
        result = self.results.get(platform)
        if callable(result):
            return result(platform, payload)
        if result is not None:
            return result
        return ok_result(platform, payload)


def collect(client: TestClient, secret: str = SECRET):
    return client.post("/metrics/collect", headers={"X-Metrics-Secret": secret})


def parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def channel_windows(session: Session, channel_id: int) -> dict[int, SocialMetricWindow]:
    session.expire_all()
    windows = session.scalars(
        select(SocialMetricWindow).where(
            SocialMetricWindow.social_post_channel_id == channel_id
        )
    )
    return {window.hours: window for window in windows}


def test_collect_requires_the_configured_secret(metrics_client: tuple[TestClient, Session]) -> None:
    client, _ = metrics_client

    assert client.post("/metrics/collect").status_code == 401
    assert collect(client, "wrong-secret").status_code == 401
    assert collect(client).status_code == 200


def test_collect_returns_503_when_secret_is_not_configured(
    metrics_client: tuple[TestClient, Session],
) -> None:
    client, _ = metrics_client
    app.state.metrics_collect_secret = ""

    response = collect(client)

    assert response.status_code == 503
    assert response.json()["detail"] == "Metrics collect secret is not configured"


def test_collect_creates_windows_and_requests_only_due_windows(
    metrics_client: tuple[TestClient, Session],
) -> None:
    client, session = metrics_client
    channel = seed_channel(session, NOW - timedelta(hours=30))
    sender = FakeSender()
    app.state.metrics_webhook_sender = sender

    response = collect(client)

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["claimed"] == 1
    assert body["captured"] == 1
    assert body["errors"] == 0

    assert len(sender.calls) == 1
    platform, payload = sender.calls[0]
    assert platform == "instagram"
    assert payload["platform"] == "instagram"
    assert payload["social_post_channel_id"] == channel.id
    assert payload["meta_media_id"] == "ig-media-1"
    assert payload["published_at"] == (NOW - timedelta(hours=30)).isoformat().replace("+00:00", "Z")
    assert payload["measured_at"] == NOW.isoformat().replace("+00:00", "Z")
    assert payload["request_id"].startswith(f"metrics-channel-{channel.id}-24h-")

    windows = channel_windows(session, channel.id)
    assert set(windows) == {24, 72, 168}
    published_at = NOW - timedelta(hours=30)
    for hours, window in windows.items():
        assert as_utc(window.due_at) == published_at + timedelta(hours=hours)

    snapshot = session.scalar(select(SocialMetricSnapshot))
    assert snapshot is not None
    assert snapshot.views == 100
    assert snapshot.reach == 80
    assert snapshot.likes == 10
    assert snapshot.reactions is None
    assert snapshot.shares == 1
    assert snapshot.saves == 3
    assert snapshot.engagements == 16
    assert snapshot.impressions == 120


def test_collect_requests_facebook_metrics_with_post_and_photo_ids(
    metrics_client: tuple[TestClient, Session],
) -> None:
    client, session = metrics_client
    seed_channel(
        session,
        NOW - timedelta(hours=30),
        platform="facebook",
        mime_type="video/mp4",
        meta_post_id="fb-post-1",
        meta_photo_id="fb-photo-1",
    )
    sender = FakeSender()
    app.state.metrics_webhook_sender = sender

    response = collect(client)

    assert response.json()["captured"] == 1
    platform, payload = sender.calls[0]
    assert platform == "facebook"
    assert payload["platform"] == "facebook"
    assert payload["meta_post_id"] == "fb-post-1"
    assert payload["meta_photo_id"] == "fb-photo-1"
    assert "meta_media_id" not in payload


def test_windows_outside_late_tolerance_are_missed_without_backfill(
    metrics_client: tuple[TestClient, Session],
) -> None:
    client, session = metrics_client
    channel = seed_channel(session, NOW - timedelta(hours=100))
    sender = FakeSender()
    app.state.metrics_webhook_sender = sender

    response = collect(client)

    body = response.json()
    assert body["claimed"] == 0
    assert body["missed"] == 2
    assert sender.calls == []

    windows = channel_windows(session, channel.id)
    assert windows[24].status == "missed"
    assert windows[72].status == "missed"
    assert windows[168].status == "pending"


def test_collect_is_idempotent_for_captured_windows(
    metrics_client: tuple[TestClient, Session],
) -> None:
    client, session = metrics_client
    seed_channel(session, NOW - timedelta(hours=30))
    sender = FakeSender()
    app.state.metrics_webhook_sender = sender

    first = collect(client).json()
    second = collect(client).json()

    assert first["captured"] == 1
    assert second["claimed"] == 0
    assert second["captured"] == 0
    assert len(sender.calls) == 1
    assert len(session.scalars(select(SocialMetricSnapshot)).all()) == 1


def test_partial_failure_is_reported_and_retried(
    metrics_client: tuple[TestClient, Session],
) -> None:
    client, session = metrics_client
    seed_channel(session, NOW - timedelta(hours=30), piece_id="FASA-IG")
    seed_channel(
        session,
        NOW - timedelta(hours=30),
        platform="facebook",
        piece_id="FASA-FB",
        meta_post_id="fb-post-1",
    )
    failure = MetricsWebhookResult(
        ok=False,
        payload={"ok": False, "message": "Meta metrics unavailable", "retryable": True},
        error="Meta metrics unavailable",
        retryable=True,
    )
    sender = FakeSender({"instagram": failure})
    app.state.metrics_webhook_sender = sender

    first = collect(client).json()

    assert first["ok"] is False
    assert first["claimed"] == 2
    assert first["captured"] == 1
    assert first["errors"] == 1
    assert {item["status"] for item in first["windows"]} == {"captured", "error"}

    ig_channel = session.scalar(
        select(SocialPostChannel).where(SocialPostChannel.platform == "instagram")
    )
    assert ig_channel is not None
    ig_window = channel_windows(session, ig_channel.id)[24]
    assert ig_window.status == "error"
    assert ig_window.last_error == "Meta metrics unavailable"
    assert ig_window.attempts == 1

    tracking = client.get("/metrics/tracking").json()
    ig_row = next(row for row in tracking if row["platform"] == "instagram")
    assert ig_row["windows"][0]["status"] == "error"

    sender.results["instagram"] = None
    second = collect(client).json()

    assert second["claimed"] == 1
    assert second["captured"] == 1
    assert len(sender.calls) == 3


def test_non_retryable_failure_is_not_retried(
    metrics_client: tuple[TestClient, Session],
) -> None:
    client, session = metrics_client
    seed_channel(session, NOW - timedelta(hours=30))
    sender = FakeSender(
        {
            "instagram": MetricsWebhookResult(
                ok=False,
                error="Permissions error",
                retryable=False,
            )
        }
    )
    app.state.metrics_webhook_sender = sender

    first = collect(client).json()
    second = collect(client).json()

    assert first["errors"] == 1
    assert second["claimed"] == 0
    assert len(sender.calls) == 1


def test_max_attempts_stops_retries(metrics_client: tuple[TestClient, Session]) -> None:
    client, session = metrics_client
    app.state.metrics_max_attempts = 1
    seed_channel(session, NOW - timedelta(hours=30))
    sender = FakeSender(
        {"instagram": MetricsWebhookResult(ok=False, error="Timeout", retryable=True)}
    )
    app.state.metrics_webhook_sender = sender

    assert collect(client).json()["errors"] == 1
    assert collect(client).json()["claimed"] == 0
    assert len(sender.calls) == 1


def test_raw_metrics_response_is_sanitized_and_bounded(
    metrics_client: tuple[TestClient, Session],
) -> None:
    client, session = metrics_client
    seed_channel(session, NOW - timedelta(hours=30))
    sender = FakeSender(
        {
            "instagram": lambda platform, payload: ok_result(
                platform,
                payload,
                raw={
                    "access_token": "super-secret-token",
                    "data": {
                        "Authorization": "Bearer abc123",
                        "value": "x" * 10000,
                    },
                },
            )
        }
    )
    app.state.metrics_webhook_sender = sender

    collect(client)

    snapshot = session.scalar(select(SocialMetricSnapshot))
    assert snapshot is not None
    raw = snapshot.raw_metrics_response
    assert raw is not None
    assert raw["access_token"] == "<redacted>"
    assert raw["data"]["Authorization"] == "<redacted>"
    assert len(raw["data"]["value"]) == 2000
    serialized = json.dumps(raw)
    assert "super-secret-token" not in serialized
    assert "Bearer abc123" not in serialized


def test_tracking_returns_direct_rows_with_all_windows(
    metrics_client: tuple[TestClient, Session],
) -> None:
    client, session = metrics_client
    seed_channel(session, NOW - timedelta(hours=30), piece_id="FASA-IMG")
    seed_channel(
        session,
        NOW - timedelta(hours=1),
        platform="facebook",
        mime_type="video/mp4",
        piece_id="FASA-VID",
        meta_post_id="fb-post-1",
    )

    response = client.get("/metrics/tracking")

    assert response.status_code == 200
    rows = response.json()
    assert isinstance(rows, list)
    assert len(rows) == 2

    row_keys = {"piece_id", "title", "platform", "media_type", "published_at", "permalink", "windows"}
    window_keys = {
        "hours",
        "due_at",
        "status",
        "captured_at",
        "views",
        "reach",
        "likes",
        "reactions",
        "comments",
        "shares",
        "saves",
        "engagements",
        "impressions",
    }
    for row in rows:
        assert set(row) == row_keys
        assert [window["hours"] for window in row["windows"]] == [24, 72, 168]
        for window in row["windows"]:
            assert set(window) == window_keys

    instagram_row = next(row for row in rows if row["platform"] == "instagram")
    assert instagram_row["piece_id"] == "FASA-IMG"
    assert instagram_row["title"] == "Pieza FASA-IMG"
    assert instagram_row["media_type"] == "image"
    assert instagram_row["permalink"].endswith("/instagram")
    published_at = parse_dt(instagram_row["published_at"])
    assert [window["status"] for window in instagram_row["windows"]] == [
        "due",
        "pending",
        "pending",
    ]
    for window in instagram_row["windows"]:
        assert parse_dt(window["due_at"]) == published_at + timedelta(hours=window["hours"])
        assert window["captured_at"] is None
        assert window["views"] is None
        assert window["likes"] is None

    facebook_row = next(row for row in rows if row["platform"] == "facebook")
    assert facebook_row["media_type"] == "video"
    assert [window["status"] for window in facebook_row["windows"]] == [
        "pending",
        "pending",
        "pending",
    ]


def test_tracking_reflects_captured_metrics(
    metrics_client: tuple[TestClient, Session],
) -> None:
    client, session = metrics_client
    seed_channel(session, NOW - timedelta(hours=30))
    app.state.metrics_webhook_sender = FakeSender()

    collect(client)
    row = client.get("/metrics/tracking").json()[0]

    first, second, third = row["windows"]
    assert first["status"] == "captured"
    assert parse_dt(first["captured_at"]) == MEASURED_AT
    assert first["views"] == 100
    assert first["reach"] == 80
    assert first["likes"] == 10
    assert first["reactions"] is None
    assert first["comments"] == 2
    assert first["shares"] == 1
    assert first["saves"] == 3
    assert first["engagements"] == 16
    assert first["impressions"] == 120

    assert second["status"] == "pending"
    assert second["captured_at"] is None
    assert second["views"] is None


def test_tracking_marks_missed_windows(
    metrics_client: tuple[TestClient, Session],
) -> None:
    client, session = metrics_client
    seed_channel(session, NOW - timedelta(hours=100))

    row = client.get("/metrics/tracking").json()[0]

    assert [window["status"] for window in row["windows"]] == [
        "missed",
        "missed",
        "pending",
    ]


def test_missing_meta_id_marks_window_error_without_calling_webhook(
    metrics_client: tuple[TestClient, Session],
) -> None:
    client, session = metrics_client
    channel = seed_channel(session, NOW - timedelta(hours=30), meta_media_id=None)
    sender = FakeSender()
    app.state.metrics_webhook_sender = sender

    body = collect(client).json()

    assert body["errors"] == 1
    assert sender.calls == []
    window = channel_windows(session, channel.id)[24]
    assert window.status == "error"
    assert "meta_media_id" in (window.last_error or "")
    assert window.attempts == 3
    assert collect(client).json()["claimed"] == 0


def test_fresh_claim_blocks_collection_and_stale_claim_is_recovered(
    metrics_client: tuple[TestClient, Session],
) -> None:
    client, session = metrics_client
    channel = seed_channel(session, NOW - timedelta(hours=30))
    ensure_metric_windows(session)
    session.commit()

    window = channel_windows(session, channel.id)[24]
    window.claim_token = "other-worker"
    window.claimed_at = NOW
    session.commit()

    sender = FakeSender()
    app.state.metrics_webhook_sender = sender

    assert collect(client).json()["claimed"] == 0
    assert sender.calls == []

    window = channel_windows(session, channel.id)[24]
    window.claimed_at = NOW - timedelta(hours=1)
    session.commit()

    assert collect(client).json()["claimed"] == 1
    assert len(sender.calls) == 1


def test_unpublished_channels_are_ignored(
    metrics_client: tuple[TestClient, Session],
) -> None:
    client, session = metrics_client
    seed_channel(session, None)
    sender = FakeSender()
    app.state.metrics_webhook_sender = sender

    assert collect(client).json()["claimed"] == 0
    assert sender.calls == []
    assert client.get("/metrics/tracking").json() == []
