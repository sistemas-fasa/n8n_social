import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db import get_session
from app.schemas.metrics import CollectResponse, CollectWindowResult, TrackingRow
from app.services.metrics import (
    CollectSummary,
    MetricsCollectConfig,
    MetricsSender,
    N8nMetricsSender,
    build_tracking,
    collect_due_metrics,
    ensure_utc,
    utcnow,
)

router = APIRouter(prefix="/metrics", tags=["metrics"])


def _state_or_setting(request: Request, attribute: str, setting_name: str):
    if hasattr(request.app.state, attribute):
        return getattr(request.app.state, attribute)
    return getattr(get_settings(), setting_name)


def get_now(request: Request) -> datetime:
    clock = getattr(request.app.state, "metrics_now", None)
    if clock is not None:
        return ensure_utc(clock()) or utcnow()
    return utcnow()


def get_collect_config(request: Request) -> MetricsCollectConfig:
    return MetricsCollectConfig(
        late_tolerance=timedelta(
            hours=int(
                _state_or_setting(
                    request, "metrics_late_tolerance_hours", "metrics_late_tolerance_hours"
                )
            )
        ),
        max_attempts=int(
            _state_or_setting(request, "metrics_max_attempts", "metrics_max_attempts")
        ),
        claim_lease=timedelta(
            minutes=int(
                _state_or_setting(
                    request, "metrics_claim_lease_minutes", "metrics_claim_lease_minutes"
                )
            )
        ),
        max_windows=int(
            _state_or_setting(
                request, "metrics_max_windows_per_run", "metrics_max_windows_per_run"
            )
        ),
    )


def get_metrics_sender(request: Request) -> MetricsSender:
    sender = getattr(request.app.state, "metrics_webhook_sender", None)
    if sender is not None:
        return sender

    settings = get_settings()
    return N8nMetricsSender(
        instagram_url=settings.n8n_instagram_metrics_webhook_url,
        facebook_url=settings.n8n_facebook_metrics_webhook_url,
        token=settings.n8n_webhook_token,
        timeout_seconds=settings.n8n_webhook_timeout_seconds,
    )


def require_metrics_secret(
    request: Request,
    x_metrics_secret: str | None = Header(default=None, alias="X-Metrics-Secret"),
) -> None:
    expected = str(
        _state_or_setting(request, "metrics_collect_secret", "metrics_collect_secret")
    )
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

    if not provided or not secrets.compare_digest(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid metrics collect secret",
        )


def _collect_response(summary: CollectSummary) -> CollectResponse:
    return CollectResponse(
        ok=summary.errors == 0,
        claimed=summary.claimed,
        captured=summary.captured,
        errors=summary.errors,
        missed=summary.missed,
        windows=[
            CollectWindowResult(
                window_id=outcome.window_id,
                channel_id=outcome.channel_id,
                hours=outcome.hours,
                status=outcome.status,
                error=outcome.error,
            )
            for outcome in summary.windows
        ],
    )


@router.post("/collect", response_model=CollectResponse)
def collect_metrics(
    request: Request,
    session: Session = Depends(get_session),
    _: None = Depends(require_metrics_secret),
) -> CollectResponse:
    summary = collect_due_metrics(
        session,
        now=get_now(request),
        sender=get_metrics_sender(request),
        config=get_collect_config(request),
    )
    return _collect_response(summary)


@router.get("/tracking", response_model=list[TrackingRow])
def get_tracking(
    request: Request,
    session: Session = Depends(get_session),
) -> list[dict]:
    return build_tracking(
        session,
        now=get_now(request),
        late_tolerance=get_collect_config(request).late_tolerance,
    )
