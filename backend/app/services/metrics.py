import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
from uuid import uuid4

import httpx
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models.social import (
    SocialMetricSnapshot,
    SocialMetricWindow,
    SocialPost,
    SocialPostChannel,
)
from app.services.fasa_adapter import adapt_request, adapt_response

WINDOW_HOURS = (24, 72, 168)
METRIC_FIELDS = (
    "views",
    "reach",
    "likes",
    "reactions",
    "comments",
    "shares",
    "saves",
    "engagements",
    "impressions",
)
SENSITIVE_KEY_PARTS = (
    "token",
    "secret",
    "password",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
)
MAX_RAW_JSON_CHARS = 8000
MAX_RAW_STRING_CHARS = 2000
MAX_ERROR_CHARS = 1000


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def isoformat_utc(value: datetime) -> str:
    normalized = ensure_utc(value)
    assert normalized is not None
    return normalized.isoformat().replace("+00:00", "Z")


def parse_datetime(value: object, fallback: datetime) -> datetime:
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return fallback
        return ensure_utc(parsed) or fallback
    return fallback


@dataclass(frozen=True)
class MetricsCollectConfig:
    late_tolerance: timedelta
    max_attempts: int
    claim_lease: timedelta
    max_windows: int = 100


@dataclass
class MetricsWebhookResult:
    ok: bool
    payload: dict | None = None
    http_status: int | None = None
    error: str | None = None
    retryable: bool = True


MetricsSender = Callable[[str, dict], MetricsWebhookResult]


@dataclass
class CollectWindowOutcome:
    window_id: int
    channel_id: int
    hours: int
    status: str
    error: str | None = None


@dataclass
class CollectSummary:
    claimed: int = 0
    captured: int = 0
    errors: int = 0
    missed: int = 0
    windows: list[CollectWindowOutcome] = field(default_factory=list)


class N8nMetricsSender:
    """Calls the documented n8n metrics webhooks for Instagram and Facebook."""

    def __init__(
        self,
        instagram_url: str,
        facebook_url: str,
        token: str = "",
        timeout_seconds: float = 30.0,
    ) -> None:
        self.instagram_url = instagram_url
        self.facebook_url = facebook_url
        self.token = token
        self.timeout_seconds = timeout_seconds

    def __call__(self, platform: str, payload: dict) -> MetricsWebhookResult:
        url = self.instagram_url if platform == "instagram" else self.facebook_url
        if not url:
            return MetricsWebhookResult(
                ok=False,
                error=f"No n8n metrics webhook configured for {platform}",
                retryable=False,
            )

        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["X-N8N-Token"] = self.token

        try:
            request_payload = adapt_request(payload)
        except ValueError:
            return MetricsWebhookResult(
                ok=False,
                error="n8n metrics request could not be adapted",
                retryable=False,
            )

        try:
            response = httpx.post(
                url,
                json=request_payload,
                headers=headers,
                timeout=self.timeout_seconds,
            )
        except httpx.HTTPError as exc:
            return MetricsWebhookResult(
                ok=False,
                error=f"n8n webhook request failed: {exc.__class__.__name__}",
                retryable=True,
            )

        if response.status_code >= 400:
            return MetricsWebhookResult(
                ok=False,
                http_status=response.status_code,
                error=f"n8n webhook returned HTTP {response.status_code}",
                retryable=response.status_code >= 500 or response.status_code == 429,
            )

        try:
            response_data = response.json()
        except ValueError:
            return MetricsWebhookResult(
                ok=False,
                http_status=response.status_code,
                error="n8n webhook returned a non-JSON response",
                retryable=True,
            )

        try:
            data = adapt_response(response_data, payload)
        except (TypeError, ValueError):
            return MetricsWebhookResult(
                ok=False,
                http_status=response.status_code,
                error="n8n webhook response could not be adapted",
                retryable=True,
            )

        if not isinstance(data, dict):
            return MetricsWebhookResult(
                ok=False,
                http_status=response.status_code,
                error="n8n webhook returned an unexpected JSON payload",
                retryable=True,
            )

        if _is_success_payload(data):
            return MetricsWebhookResult(ok=True, payload=data, http_status=response.status_code)

        return MetricsWebhookResult(
            ok=False,
            payload=data,
            http_status=response.status_code,
            error=_payload_error(data) or "n8n webhook returned ok=false",
            retryable=bool(data.get("retryable", True)),
        )


def _is_success_payload(data: dict) -> bool:
    """Accepts the legacy `ok` format and the `MEASURED` status format."""
    if data.get("ok") is True:
        return True
    status = data.get("status")
    return isinstance(status, str) and status.strip().upper() in ("OK", "MEASURED")


def _is_social_permalink(value: object) -> bool:
    if not isinstance(value, str):
        return False
    parsed = urlparse(value)
    if parsed.scheme != "https":
        return False
    host = (parsed.hostname or "").lower()
    return any(
        host == domain or host.endswith(f".{domain}")
        for domain in ("instagram.com", "facebook.com")
    )


def _payload_error(payload: dict | None) -> str | None:
    if not isinstance(payload, dict):
        return None
    message = payload.get("message") or payload.get("error_code")
    return str(message) if message else None


def _short_error(message: str | None) -> str:
    return (message or "Metrics collection failed")[:MAX_ERROR_CHARS]


def _metric_value(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _metric_values(metrics: dict) -> dict[str, int | None]:
    """Reads canonical metric names plus the FASA/Meta operational aliases."""
    insights = metrics.get("insights")
    if not isinstance(insights, dict):
        insights = {}

    def first(*candidates: object) -> int | None:
        for candidate in candidates:
            value = _metric_value(candidate)
            if value is not None:
                return value
        return None

    return {
        "views": first(
            metrics.get("views"),
            insights.get("views"),
            insights.get("post_media_view"),
        ),
        "reach": first(metrics.get("reach"), insights.get("reach")),
        "likes": first(metrics.get("likes"), metrics.get("like_count")),
        "reactions": first(metrics.get("reactions"), metrics.get("reactions_count")),
        "comments": first(metrics.get("comments"), metrics.get("comments_count")),
        "shares": first(metrics.get("shares"), metrics.get("shares_count")),
        "saves": first(metrics.get("saves"), insights.get("saved")),
        "engagements": first(metrics.get("engagements"), insights.get("total_interactions")),
        "impressions": first(metrics.get("impressions")),
    }


def _sanitize_value(value: object, depth: int = 0) -> object:
    if depth > 6:
        return "<truncated>"
    if isinstance(value, dict):
        sanitized: dict[str, object] = {}
        for key, item in value.items():
            key_text = str(key)
            if any(part in key_text.lower() for part in SENSITIVE_KEY_PARTS):
                sanitized[key_text] = "<redacted>"
            else:
                sanitized[key_text] = _sanitize_value(item, depth + 1)
        return sanitized
    if isinstance(value, list):
        return [_sanitize_value(item, depth + 1) for item in value[:50]]
    if isinstance(value, str):
        return value[:MAX_RAW_STRING_CHARS]
    return value


def safe_raw(value: object) -> dict | None:
    """Sanitizes and bounds an external webhook payload before persisting it."""
    if value is None:
        return None
    sanitized = _sanitize_value(value)
    serialized = json.dumps(sanitized, ensure_ascii=False, default=str)
    if len(serialized) > MAX_RAW_JSON_CHARS:
        return {"truncated": True, "preview": serialized[:MAX_RAW_JSON_CHARS]}
    if isinstance(sanitized, dict):
        return sanitized
    return {"value": sanitized}


def published_channels(session: Session) -> list[SocialPostChannel]:
    return list(
        session.scalars(
            select(SocialPostChannel)
            .options(joinedload(SocialPostChannel.social_post).joinedload(SocialPost.asset))
            .where(SocialPostChannel.published_at.is_not(None))
            .order_by(SocialPostChannel.published_at, SocialPostChannel.id)
        )
    )


def ensure_metric_windows(
    session: Session,
    channels: list[SocialPostChannel] | None = None,
) -> int:
    """Creates the 24/72/168 h tracking windows for published channels, once per window."""
    if channels is None:
        channels = published_channels(session)
    if not channels:
        return 0

    channel_ids = [channel.id for channel in channels]
    existing = {
        (channel_id, hours)
        for channel_id, hours in session.execute(
            select(SocialMetricWindow.social_post_channel_id, SocialMetricWindow.hours).where(
                SocialMetricWindow.social_post_channel_id.in_(channel_ids)
            )
        ).all()
    }

    created = 0
    for channel in channels:
        published_at = ensure_utc(channel.published_at)
        if published_at is None:
            continue
        for hours in WINDOW_HOURS:
            if (channel.id, hours) in existing:
                continue
            try:
                with session.begin_nested():
                    session.add(
                        SocialMetricWindow(
                            social_post_channel_id=channel.id,
                            hours=hours,
                            due_at=published_at + timedelta(hours=hours),
                            status="pending",
                        )
                    )
                created += 1
            except IntegrityError:
                continue
    return created


def mark_expired_windows(session: Session, now: datetime, late_tolerance: timedelta) -> int:
    result = session.execute(
        update(SocialMetricWindow)
        .where(
            SocialMetricWindow.status.in_(("pending", "due")),
            SocialMetricWindow.due_at < now - late_tolerance,
        )
        .values(status="missed")
        .execution_options(synchronize_session=False)
    )
    return result.rowcount or 0


def _claimable_conditions(now: datetime, config: MetricsCollectConfig) -> tuple:
    return (
        SocialMetricWindow.status.in_(("pending", "due", "error")),
        SocialMetricWindow.due_at <= now,
        SocialMetricWindow.due_at >= now - config.late_tolerance,
        or_(
            SocialMetricWindow.claim_token.is_(None),
            SocialMetricWindow.claimed_at < now - config.claim_lease,
        ),
        or_(
            SocialMetricWindow.status != "error",
            SocialMetricWindow.attempts < config.max_attempts,
        ),
    )


def _candidate_windows(
    session: Session,
    now: datetime,
    config: MetricsCollectConfig,
) -> list[SocialMetricWindow]:
    return list(
        session.scalars(
            select(SocialMetricWindow)
            .where(*_claimable_conditions(now, config))
            .order_by(SocialMetricWindow.due_at, SocialMetricWindow.id)
            .limit(config.max_windows)
        )
    )


def _claim_window(
    session: Session,
    window_id: int,
    token: str,
    now: datetime,
    config: MetricsCollectConfig,
) -> bool:
    result = session.execute(
        update(SocialMetricWindow)
        .where(
            SocialMetricWindow.id == window_id,
            *_claimable_conditions(now, config),
        )
        .values(
            claim_token=token,
            claimed_at=now,
            attempts=SocialMetricWindow.attempts + 1,
        )
        .execution_options(synchronize_session=False)
    )
    return (result.rowcount or 0) == 1


def build_metrics_request(
    window: SocialMetricWindow,
    channel: SocialPostChannel,
    now: datetime,
) -> dict:
    due_at = ensure_utc(window.due_at) or now
    payload: dict = {
        "request_id": (
            f"metrics-channel-{channel.id}-{window.hours}h-{due_at:%Y%m%dT%H%M%SZ}"
        ),
        "social_post_channel_id": channel.id,
        "platform": channel.platform,
        "published_at": isoformat_utc(channel.published_at) if channel.published_at else None,
        "measured_at": isoformat_utc(now),
    }
    if channel.platform == "instagram":
        payload["meta_media_id"] = channel.meta_media_id
    elif channel.platform == "facebook":
        payload["meta_post_id"] = channel.meta_post_id
        payload["meta_photo_id"] = channel.meta_photo_id
    return payload


def required_meta_id_error(channel: SocialPostChannel) -> str | None:
    if channel.platform == "instagram" and not channel.meta_media_id:
        return "Instagram channel has no meta_media_id"
    if channel.platform == "facebook" and not (channel.meta_post_id or channel.meta_photo_id):
        return "Facebook channel has no meta_post_id or meta_photo_id"
    return None


def _collect_window(
    session: Session,
    window_id: int,
    token: str,
    now: datetime,
    sender: MetricsSender,
    config: MetricsCollectConfig,
) -> CollectWindowOutcome:
    window = session.scalar(
        select(SocialMetricWindow)
        .options(
            joinedload(SocialMetricWindow.social_post_channel)
            .joinedload(SocialPostChannel.social_post)
            .joinedload(SocialPost.asset)
        )
        .where(SocialMetricWindow.id == window_id)
    )
    if window is None or window.claim_token != token:
        return CollectWindowOutcome(window_id, 0, 0, "skipped", "Claim lost")

    channel = window.social_post_channel
    hours = window.hours
    payload = build_metrics_request(window, channel, now)

    meta_error = required_meta_id_error(channel)
    if meta_error:
        result = MetricsWebhookResult(ok=False, error=meta_error, retryable=False)
    else:
        result = sender(channel.platform, payload)

    if result.ok:
        payload_data = result.payload or {}
        metrics = payload_data.get("metrics")
        metric_values = _metric_values(metrics) if isinstance(metrics, dict) else {}
        permalink = payload_data.get("permalink")
        if permalink is None and isinstance(metrics, dict):
            permalink = metrics.get("permalink")
        if _is_social_permalink(permalink) and channel.permalink != permalink:
            channel.permalink = permalink
        if not isinstance(metrics, dict):
            result = MetricsWebhookResult(
                ok=False,
                payload=result.payload,
                error="n8n metrics response is missing the metrics object",
                retryable=True,
            )
        elif not any(value is not None for value in metric_values.values()):
            result = MetricsWebhookResult(
                ok=False,
                payload=result.payload,
                error="n8n metrics response has no metric values",
                retryable=True,
            )
        else:
            measured_at = parse_datetime(payload_data.get("measured_at"), now)
            snapshot = SocialMetricSnapshot(
                social_post_channel_id=channel.id,
                measured_at=measured_at,
                **metric_values,
                raw_metrics_response=safe_raw(payload_data.get("raw")),
            )
            session.add(snapshot)
            session.flush()
            updated = session.execute(
                update(SocialMetricWindow)
                .where(
                    SocialMetricWindow.id == window_id,
                    SocialMetricWindow.claim_token == token,
                )
                .values(
                    status="captured",
                    captured_at=measured_at,
                    snapshot_id=snapshot.id,
                    claim_token=None,
                    claimed_at=None,
                    last_error=None,
                )
                .execution_options(synchronize_session=False)
            )
            if (updated.rowcount or 0) == 1:
                session.commit()
                return CollectWindowOutcome(window_id, channel.id, hours, "captured")
            session.rollback()
            return CollectWindowOutcome(window_id, channel.id, hours, "skipped", "Claim lost")

    message = _short_error(result.error or _payload_error(result.payload))
    values: dict = {
        "status": "error",
        "claim_token": None,
        "claimed_at": None,
        "last_error": message,
    }
    if not result.retryable:
        values["attempts"] = config.max_attempts

    updated = session.execute(
        update(SocialMetricWindow)
        .where(
            SocialMetricWindow.id == window_id,
            SocialMetricWindow.claim_token == token,
        )
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    if (updated.rowcount or 0) == 1:
        session.commit()
        return CollectWindowOutcome(window_id, channel.id, hours, "error", message)
    session.rollback()
    return CollectWindowOutcome(window_id, channel.id, hours, "skipped", "Claim lost")


def collect_due_metrics(
    session: Session,
    now: datetime,
    sender: MetricsSender,
    config: MetricsCollectConfig,
) -> CollectSummary:
    """Collects due windows. Each window is claimed atomically so concurrent runs do not duplicate work."""
    ensure_metric_windows(session)
    summary = CollectSummary()
    summary.missed = mark_expired_windows(session, now, config.late_tolerance)
    session.commit()

    claimed: list[tuple[int, str]] = []
    for window in _candidate_windows(session, now, config):
        token = uuid4().hex
        if _claim_window(session, window.id, token, now, config):
            claimed.append((window.id, token))
    session.commit()

    summary.claimed = len(claimed)
    for window_id, token in claimed:
        outcome = _collect_window(session, window_id, token, now, sender, config)
        summary.windows.append(outcome)
        if outcome.status == "captured":
            summary.captured += 1
        elif outcome.status == "error":
            summary.errors += 1
    return summary


def _effective_status(
    window: SocialMetricWindow | None,
    due_at: datetime,
    now: datetime,
    late_tolerance: timedelta,
) -> str:
    if window is not None and window.status in ("captured", "error"):
        return window.status
    if window is not None and window.status == "missed":
        return "missed"
    if now < due_at:
        return "pending"
    if now <= due_at + late_tolerance:
        return "due"
    return "missed"


def media_type_for(post: SocialPost) -> str:
    mime_type = post.asset.mime_type if post.asset else ""
    return "video" if (mime_type or "").lower().startswith("video/") else "image"


def build_tracking(
    session: Session,
    now: datetime,
    late_tolerance: timedelta,
) -> list[dict]:
    channels = published_channels(session)
    if not channels:
        return []

    channel_ids = [channel.id for channel in channels]
    windows = list(
        session.scalars(
            select(SocialMetricWindow).where(
                SocialMetricWindow.social_post_channel_id.in_(channel_ids)
            )
        )
    )
    window_map = {(window.social_post_channel_id, window.hours): window for window in windows}

    snapshot_ids = [window.snapshot_id for window in windows if window.snapshot_id]
    snapshots = (
        {
            snapshot.id: snapshot
            for snapshot in session.scalars(
                select(SocialMetricSnapshot).where(
                    SocialMetricSnapshot.id.in_(snapshot_ids)
                )
            )
        }
        if snapshot_ids
        else {}
    )

    rows: list[dict] = []
    for channel in channels:
        post = channel.social_post
        published_at = ensure_utc(channel.published_at)
        if published_at is None:
            continue

        window_rows: list[dict] = []
        for hours in WINDOW_HOURS:
            due_at = published_at + timedelta(hours=hours)
            window = window_map.get((channel.id, hours))
            status = _effective_status(window, due_at, now, late_tolerance)
            snapshot = (
                snapshots.get(window.snapshot_id)
                if window is not None and window.snapshot_id
                else None
            )
            window_rows.append(
                {
                    "hours": hours,
                    "due_at": due_at,
                    "status": status,
                    "captured_at": (
                        ensure_utc(window.captured_at)
                        if window is not None and window.captured_at
                        else None
                    ),
                    **{
                        name: getattr(snapshot, name) if snapshot is not None else None
                        for name in METRIC_FIELDS
                    },
                }
            )

        rows.append(
            {
                "piece_id": post.piece_id,
                "title": post.title,
                "platform": channel.platform,
                "media_type": media_type_for(post),
                "published_at": published_at,
                "permalink": channel.permalink,
                "windows": window_rows,
            }
        )
    return rows
