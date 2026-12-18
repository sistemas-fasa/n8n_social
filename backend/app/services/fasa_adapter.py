"""Adaptador puro para los webhooks operativos de n8n.

El modulo no hace I/O ni conoce la base de datos: recibe y devuelve
estructuras Python para que otro proceso las persista o las reenvie.

``adapt_request`` conserva el payload y agrega los aliases que usan los
flujos de n8n (``media_id`` para Instagram; ``post_id``/``photo_id`` para
Facebook). ``adapt_response`` deja intacto el contrato canonico (respuestas
con ``ok``) y aplana las respuestas operativas con ``status == "MEASURED"``.

Los contadores ausentes se representan con ``None``; un ``0`` nunca se
descarta. Los datos invalidos siempre producen ``ValueError``.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any


SUPPORTED_PLATFORMS = ("instagram", "facebook")


def adapt_request(payload: dict) -> dict:
    """Devuelve una copia del payload con los aliases operativos.

    No modifica ``payload``. Los campos originales se conservan y los
    aliases solo se agregan si no existen ya.
    """

    if not isinstance(payload, dict):
        raise ValueError("payload debe ser un dict")

    adapted = deepcopy(payload)
    platform = adapted.get("platform")
    platform = platform.strip().lower() if isinstance(platform, str) else None

    if platform == "instagram":
        adapted.setdefault("media_id", adapted.get("meta_media_id"))
    elif platform == "facebook":
        adapted.setdefault("post_id", adapted.get("meta_post_id"))
        adapted.setdefault("photo_id", adapted.get("meta_photo_id"))

    return adapted


def adapt_response(data: Any, payload: dict) -> dict:
    """Normaliza una respuesta de n8n al contrato interno plano.

    ``data`` puede ser un objeto o una lista unitaria (un solo objeto).
    Si la respuesta ya trae ``ok`` se devuelve tal cual (copia). Si trae
    ``status == "MEASURED"`` se construye ``{ok, platform,
    social_post_channel_id, permalink, raw, metrics}`` con las metricas
    planas. Cualquier otro estado se devuelve sin cambios.
    """

    if not isinstance(payload, dict):
        raise ValueError("payload debe ser un dict")

    source = _single_object(data)

    if "ok" in source:
        return deepcopy(source)

    if _is_measured(source):
        return _adapt_measured(source, payload)

    return deepcopy(source)


def _single_object(data: Any) -> dict:
    if isinstance(data, list):
        if len(data) != 1:
            raise ValueError("data debe ser un objeto o una lista unitaria")
        data = data[0]

    if not isinstance(data, dict):
        raise ValueError("data debe ser un objeto o una lista unitaria de objetos")

    return data


def _is_measured(source: dict) -> bool:
    status = source.get("status")
    return isinstance(status, str) and status.strip().upper() == "MEASURED"


def _adapt_measured(source: dict, payload: dict) -> dict:
    platform = _resolve_platform(source, payload)
    channel_id = _resolve_channel_id(source, payload)
    _validate_meta_ids(source, payload, platform)

    insights = source.get("insights")
    insights = insights if isinstance(insights, dict) else {}

    views = insights.get("views")
    if views is None:
        views = insights.get("post_media_view")

    return deepcopy(
        {
            "ok": True,
            "platform": platform,
            "social_post_channel_id": channel_id,
            "permalink": source.get("permalink"),
            "raw": source,
            "metrics": {
                "views": views,
                "likes": source.get("like_count"),
                "comments": source.get("comments_count"),
                "reactions": source.get("reactions_count"),
                "shares": source.get("shares_count"),
                "saves": insights.get("saved"),
                "engagements": insights.get("total_interactions"),
                "reach": insights.get("reach"),
            },
        }
    )


def _normalize_platform(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"plataforma invalida: {value!r}")
    normalized = value.strip().lower()
    return normalized or None


def _resolve_platform(source: dict, payload: dict) -> str:
    data_platform = _normalize_platform(source.get("platform"))
    payload_platform = _normalize_platform(payload.get("platform"))

    if data_platform and payload_platform and data_platform != payload_platform:
        raise ValueError(
            "plataforma inconsistente: "
            f"respuesta={data_platform!r}, payload={payload_platform!r}"
        )

    platform = data_platform or payload_platform
    if platform not in SUPPORTED_PLATFORMS:
        raise ValueError(f"plataforma no soportada: {platform!r}")
    return platform


def _resolve_channel_id(source: dict, payload: dict) -> Any:
    payload_id = _validated_id(
        payload.get("social_post_channel_id"), "social_post_channel_id"
    )
    data_id = _validated_id(
        source.get("social_post_channel_id"), "social_post_channel_id"
    )

    if payload_id is not None and data_id is not None and str(payload_id) != str(data_id):
        raise ValueError(
            "social_post_channel_id inconsistente entre respuesta y payload"
        )

    channel_id = payload_id if payload_id is not None else data_id
    if channel_id is None:
        raise ValueError("social_post_channel_id es obligatorio")
    return channel_id


def _validate_meta_ids(source: dict, payload: dict, platform: str) -> None:
    if platform == "instagram":
        _resolve_id(
            "media_id",
            source.get("media_id"),
            source.get("meta_media_id"),
            payload.get("media_id"),
            payload.get("meta_media_id"),
        )
        return

    post_id = _resolve_id(
        "post_id",
        source.get("post_id"),
        payload.get("post_id"),
        payload.get("meta_post_id"),
    )
    photo_id = _resolve_id(
        "photo_id",
        source.get("photo_id"),
        payload.get("photo_id"),
        payload.get("meta_photo_id"),
    )
    target_id = _validated_id(source.get("target_id"), "target_id")
    if target_id is None:
        return

    known = [value for value in (post_id, photo_id) if value is not None]
    if known and str(target_id) not in {str(value) for value in known}:
        raise ValueError(f"target_id inconsistente: {target_id!r}")


def _resolve_id(label: str, *candidates: Any) -> Any:
    resolved = None

    for candidate in candidates:
        value = _validated_id(candidate, label)
        if value is None:
            continue
        if resolved is None:
            resolved = value
        elif str(resolved) != str(value):
            raise ValueError(f"{label} inconsistente: {resolved!r} != {value!r}")

    return resolved


def _validated_id(value: Any, label: str) -> Any:
    if value is None:
        return None

    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError(f"{label} invalido: {value!r}")

    if isinstance(value, str) and not value.strip():
        raise ValueError(f"{label} invalido: valor vacio")

    return value
