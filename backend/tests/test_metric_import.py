from collections.abc import Generator
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.api.metric_import as metric_import
from app.api.metric_import import METRICS_SECRET_HEADER
from app.api.metric_import import router as metrics_router
from app.core.config import get_settings
from app.db import Base, get_session
from app.models.social import SocialAsset, SocialPost, SocialPostChannel

METRICS_SECRET = "test-metrics-secret"
AUTH_HEADERS = {METRICS_SECRET_HEADER: METRICS_SECRET}


def _utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


@pytest.fixture()
def metric_client() -> Generator[tuple[TestClient, sessionmaker, FastAPI], None, None]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    test_app = FastAPI()
    test_app.include_router(metrics_router)
    test_app.state.metrics_collect_secret = METRICS_SECRET

    def override_get_session() -> Generator[Session, None, None]:
        with TestingSessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session
    with TestClient(test_app) as client:
        yield client, TestingSessionLocal, test_app


def published_payload(**overrides) -> dict:
    payload = {
        "status": "PUBLISHED",
        "piece_id": "FASA-2026-0001",
        "media_type": "image",
        "image_url": "https://static.example.com/fasa/pieza-0001.jpg",
        "video_url": None,
        "instagram_status": "PUBLISHED",
        "instagram_media_id": "ig-media-1",
        "facebook_status": "PUBLISHED",
        "facebook_post_id": "fb-post-1",
        "facebook_photo_id": "fb-photo-1",
        "facebook_video_id": None,
        "published_at": "2026-06-22T15:01:10-03:00",
    }
    payload.update(overrides)
    return payload


@pytest.mark.parametrize("headers", [{}, {METRICS_SECRET_HEADER: "wrong-secret"}])
def test_published_rejects_missing_or_invalid_secret(
    metric_client: tuple[TestClient, sessionmaker, FastAPI],
    headers: dict[str, str],
) -> None:
    client, _, _ = metric_client

    response = client.post("/metrics/published", json=published_payload(), headers=headers)

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid metrics collect secret"


def test_published_reports_unconfigured_server_secret(
    metric_client: tuple[TestClient, sessionmaker, FastAPI],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _, test_app = metric_client
    del test_app.state.metrics_collect_secret
    monkeypatch.delenv("METRICS_COLLECT_SECRET", raising=False)
    monkeypatch.setattr(metric_import, "get_settings", lambda: SimpleNamespace())

    response = client.post("/metrics/published", json=published_payload(), headers=AUTH_HEADERS)

    assert response.status_code == 503
    assert response.json()["detail"] == "Metrics collect secret is not configured"


def test_published_accepts_secret_from_environment(
    metric_client: tuple[TestClient, sessionmaker, FastAPI],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _, test_app = metric_client
    del test_app.state.metrics_collect_secret
    monkeypatch.setenv("METRICS_COLLECT_SECRET", "env-metrics-secret")
    get_settings.cache_clear()

    response = client.post(
        "/metrics/published",
        json=published_payload(),
        headers={METRICS_SECRET_HEADER: "env-metrics-secret"},
    )

    assert response.status_code == 200


def test_published_accepts_bearer_secret(
    metric_client: tuple[TestClient, sessionmaker, FastAPI],
) -> None:
    client, _, _ = metric_client

    response = client.post(
        "/metrics/published",
        json=published_payload(),
        headers={"Authorization": f"Bearer {METRICS_SECRET}"},
    )

    assert response.status_code == 200


def test_import_creates_post_asset_and_published_channels(
    metric_client: tuple[TestClient, sessionmaker, FastAPI],
) -> None:
    client, session_factory, _ = metric_client

    response = client.post("/metrics/published", json=published_payload(), headers=AUTH_HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["piece_id"] == "FASA-2026-0001"
    assert body["post_created"] is True
    assert body["asset_created"] is True
    assert {channel["platform"] for channel in body["channels"]} == {"instagram", "facebook"}
    assert all(channel["created"] for channel in body["channels"])
    assert _utc(body["published_at"]) == datetime(2026, 6, 22, 18, 1, 10, tzinfo=timezone.utc)

    with session_factory() as session:
        post = session.scalar(select(SocialPost).where(SocialPost.piece_id == "FASA-2026-0001"))
        assert post is not None
        assert post.status == "publicado"
        assert post.asset is not None
        assert post.asset.public_url == "https://static.example.com/fasa/pieza-0001.jpg"
        channels = {channel.platform: channel for channel in session.scalars(select(SocialPostChannel))}
        assert channels["instagram"].status == "publicado"
        assert channels["instagram"].meta_media_id == "ig-media-1"
        assert channels["facebook"].meta_post_id == "fb-post-1"
        assert channels["facebook"].meta_photo_id == "fb-photo-1"
        assert channels["instagram"].published_at == datetime(2026, 6, 22, 18, 1, 10)


def test_import_is_idempotent(
    metric_client: tuple[TestClient, sessionmaker, FastAPI],
) -> None:
    client, session_factory, _ = metric_client

    first = client.post("/metrics/published", json=published_payload(), headers=AUTH_HEADERS)
    second = client.post("/metrics/published", json=published_payload(), headers=AUTH_HEADERS)

    assert first.status_code == 200
    assert second.status_code == 200
    second_body = second.json()
    assert second_body["post_created"] is False
    assert second_body["asset_created"] is False
    assert all(channel["created"] is False for channel in second_body["channels"])
    assert {channel["channel_id"] for channel in first.json()["channels"]} == {
        channel["channel_id"] for channel in second_body["channels"]
    }

    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(SocialPost)) == 1
        assert session.scalar(select(func.count()).select_from(SocialAsset)) == 1
        assert session.scalar(select(func.count()).select_from(SocialPostChannel)) == 2


def test_import_reuses_existing_post_and_asset(
    metric_client: tuple[TestClient, sessionmaker, FastAPI],
) -> None:
    client, session_factory, _ = metric_client
    with session_factory() as session:
        asset = SocialAsset(
            file_name="existente.jpg",
            public_url="https://static.example.com/fasa/pieza-0001.jpg",
            mime_type="image/jpeg",
        )
        session.add(asset)
        session.flush()
        post = SocialPost(
            piece_id="FASA-2026-0001",
            title="Titulo original",
            asset_id=asset.id,
            status="aprobado",
        )
        session.add(post)
        session.commit()
        post_id = post.id
        asset_id = asset.id

    response = client.post("/metrics/published", json=published_payload(), headers=AUTH_HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["post_created"] is False
    assert body["asset_created"] is False
    assert body["social_post_id"] == post_id
    assert body["asset_id"] == asset_id

    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(SocialPost)) == 1
        assert session.scalar(select(func.count()).select_from(SocialAsset)) == 1
        post = session.get(SocialPost, post_id)
        assert post.title == "Titulo original"
        assert post.status == "publicado"
        assert post.asset_id == asset_id


def test_import_does_not_overwrite_existing_channel_data(
    metric_client: tuple[TestClient, sessionmaker, FastAPI],
) -> None:
    client, session_factory, _ = metric_client
    original_published_at = datetime(2026, 1, 1, 12, 0, 0)
    with session_factory() as session:
        post = SocialPost(piece_id="FASA-2026-0001", title="Titulo original", status="programado")
        session.add(post)
        session.flush()
        session.add(
            SocialPostChannel(
                social_post_id=post.id,
                platform="instagram",
                status="publicado",
                meta_media_id="existing-media",
                published_at=original_published_at,
            )
        )
        session.commit()
        post_id = post.id

    response = client.post(
        "/metrics/published",
        json=published_payload(instagram_media_id="new-media"),
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    with session_factory() as session:
        instagram = session.scalar(
            select(SocialPostChannel).where(SocialPostChannel.platform == "instagram")
        )
        assert instagram.meta_media_id == "existing-media"
        assert instagram.published_at == original_published_at
        facebook = session.scalar(
            select(SocialPostChannel).where(SocialPostChannel.platform == "facebook")
        )
        assert facebook.meta_post_id == "fb-post-1"
        assert facebook.meta_photo_id == "fb-photo-1"
        assert session.get(SocialPost, post_id).title == "Titulo original"


def test_import_skipped_platform_does_not_create_channel(
    metric_client: tuple[TestClient, sessionmaker, FastAPI],
) -> None:
    client, session_factory, _ = metric_client

    response = client.post(
        "/metrics/published",
        json=published_payload(instagram_status="SKIPPED", instagram_media_id=None),
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    assert [channel["platform"] for channel in response.json()["channels"]] == ["facebook"]
    with session_factory() as session:
        platforms = list(session.scalars(select(SocialPostChannel.platform)))
        assert platforms == ["facebook"]


def test_import_video_result_maps_facebook_video_id(
    metric_client: tuple[TestClient, sessionmaker, FastAPI],
) -> None:
    client, session_factory, _ = metric_client

    response = client.post(
        "/metrics/published",
        json=published_payload(
            media_type="video",
            image_url=None,
            video_url="https://static.example.com/fasa/pieza-0001.mp4",
            instagram_media_id="ig-video-1",
            facebook_photo_id=None,
            facebook_video_id="fb-video-1",
        ),
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    with session_factory() as session:
        asset = session.scalar(select(SocialAsset))
        assert asset.mime_type == "video/mp4"
        assert asset.public_url == "https://static.example.com/fasa/pieza-0001.mp4"
        instagram = session.scalar(
            select(SocialPostChannel).where(SocialPostChannel.platform == "instagram")
        )
        facebook = session.scalar(
            select(SocialPostChannel).where(SocialPostChannel.platform == "facebook")
        )
        assert instagram.meta_media_id == "ig-video-1"
        assert facebook.meta_media_id == "fb-video-1"


def test_import_rejects_published_at_without_timezone(
    metric_client: tuple[TestClient, sessionmaker, FastAPI],
) -> None:
    client, _, _ = metric_client

    response = client.post(
        "/metrics/published",
        json=published_payload(published_at="2026-06-22T15:01:10"),
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 422
