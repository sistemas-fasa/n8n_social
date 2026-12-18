from copy import deepcopy

import pytest

from app.services.fasa_adapter import adapt_request, adapt_response


IG_PAYLOAD = {
    "request_id": "metrics-channel-456-2026-06-23T15:00:00Z",
    "social_post_channel_id": 456,
    "platform": "instagram",
    "meta_media_id": "17890000000000000",
    "published_at": "2026-06-22T15:01:10Z",
    "measured_at": "2026-06-23T15:00:00Z",
}

FB_PAYLOAD = {
    "request_id": "metrics-channel-457-2026-06-23T15:00:00Z",
    "social_post_channel_id": 457,
    "platform": "facebook",
    "meta_post_id": "200000000000001_100000000000001",
    "meta_photo_id": "100000000000001",
    "published_at": "2026-06-22T15:01:20Z",
    "measured_at": "2026-06-23T15:00:00Z",
}

EMPTY_METRICS = {
    "views": None,
    "likes": None,
    "comments": None,
    "reactions": None,
    "shares": None,
    "saves": None,
    "engagements": None,
    "reach": None,
}


def test_adapt_request_instagram_adds_media_id_alias() -> None:
    payload = {
        "request_id": "r-1",
        "platform": "instagram",
        "meta_media_id": "17890000000000000",
    }

    adapted = adapt_request(payload)

    assert adapted == {
        "request_id": "r-1",
        "platform": "instagram",
        "meta_media_id": "17890000000000000",
        "media_id": "17890000000000000",
    }


def test_adapt_request_facebook_adds_post_and_photo_aliases() -> None:
    payload = {
        "platform": "facebook",
        "meta_post_id": "200000000000001_100000000000001",
        "meta_photo_id": "100000000000001",
    }

    adapted = adapt_request(payload)

    assert adapted["post_id"] == "200000000000001_100000000000001"
    assert adapted["photo_id"] == "100000000000001"
    assert adapted["meta_post_id"] == "200000000000001_100000000000001"
    assert adapted["meta_photo_id"] == "100000000000001"


def test_adapt_request_does_not_overwrite_existing_aliases() -> None:
    payload = {
        "platform": "instagram",
        "media_id": "existing",
        "meta_media_id": "new",
    }

    assert adapt_request(payload)["media_id"] == "existing"


def test_adapt_request_leaves_unknown_platforms_untouched() -> None:
    payload = {"platform": "tiktok", "meta_media_id": "1789"}

    assert adapt_request(payload) == payload


def test_adapt_request_does_not_mutate_payload() -> None:
    payload = deepcopy(IG_PAYLOAD)

    adapt_request(payload)

    assert payload == IG_PAYLOAD


def test_adapt_request_rejects_non_dict_payload() -> None:
    with pytest.raises(ValueError):
        adapt_request([])  # type: ignore[arg-type]


def test_adapt_response_keeps_canonical_contract() -> None:
    canonical = {
        "ok": False,
        "platform": "facebook",
        "social_post_channel_id": 457,
        "error_code": "META_METRICS_ERROR",
        "message": "No se pudieron obtener metricas del post.",
        "raw": {"error": {"message": "Permissions error"}},
    }

    result = adapt_response(canonical, FB_PAYLOAD)

    assert result == canonical
    assert result is not canonical


def test_adapt_response_unwraps_unit_list() -> None:
    canonical = {"ok": True, "platform": "instagram"}

    assert adapt_response([canonical], IG_PAYLOAD) == canonical


def test_adapt_response_unwraps_unit_list_for_measured() -> None:
    data = {"status": "MEASURED", "platform": "instagram", "like_count": 2}

    result = adapt_response([data], IG_PAYLOAD)

    assert result["ok"] is True
    assert result["metrics"]["likes"] == 2


@pytest.mark.parametrize("data", [[], [{"a": 1}, {"b": 2}]])
def test_adapt_response_rejects_non_unit_lists(data: list) -> None:
    with pytest.raises(ValueError):
        adapt_response(data, IG_PAYLOAD)


@pytest.mark.parametrize("data", ["text", 1, None, [1], 1.5])
def test_adapt_response_rejects_invalid_objects(data: object) -> None:
    with pytest.raises(ValueError):
        adapt_response(data, IG_PAYLOAD)


@pytest.mark.parametrize("payload", [[], None, "payload", 1])
def test_adapt_response_rejects_non_dict_payload(payload: object) -> None:
    with pytest.raises(ValueError):
        adapt_response({"status": "MEASURED", "platform": "instagram"}, payload)  # type: ignore[arg-type]


def test_adapt_response_measured_instagram_flattens_metrics() -> None:
    data = {
        "status": "MEASURED",
        "platform": "instagram",
        "media_id": "17890000000000000",
        "permalink": "https://www.instagram.com/p/example/",
        "like_count": 0,
        "comments_count": 4,
        "insights": {
            "views": 1500,
            "reach": 0,
            "saved": 0,
            "total_interactions": 50,
            "error": None,
            "raw": {"data": []},
        },
        "raw": {"data": []},
    }

    result = adapt_response(data, IG_PAYLOAD)

    assert result == {
        "ok": True,
        "platform": "instagram",
        "social_post_channel_id": 456,
        "permalink": "https://www.instagram.com/p/example/",
        "raw": data,
        "metrics": {
            "views": 1500,
            "likes": 0,
            "comments": 4,
            "reactions": None,
            "shares": None,
            "saves": 0,
            "engagements": 50,
            "reach": 0,
        },
    }
    assert result["raw"] is not data
    assert set(result["metrics"]) == set(EMPTY_METRICS)


def test_adapt_response_measured_facebook_flattens_metrics() -> None:
    data = {
        "status": "MEASURED",
        "platform": "facebook",
        "target_id": "200000000000001_100000000000001",
        "permalink": "https://www.facebook.com/example/posts/100000000000001",
        "reactions_count": 0,
        "comments_count": 3,
        "shares_count": 7,
        "insights": {
            "post_media_view": 0,
            "reach": 12,
            "saved": 1,
            "total_interactions": 10,
        },
    }

    result = adapt_response(data, FB_PAYLOAD)

    assert result["ok"] is True
    assert result["platform"] == "facebook"
    assert result["social_post_channel_id"] == 457
    assert result["permalink"] == "https://www.facebook.com/example/posts/100000000000001"
    assert result["raw"] == data
    assert result["metrics"] == {
        "views": 0,
        "likes": None,
        "comments": 3,
        "reactions": 0,
        "shares": 7,
        "saves": 1,
        "engagements": 10,
        "reach": 12,
    }


def test_adapt_response_measured_missing_fields_are_none() -> None:
    data = {"status": "MEASURED", "platform": "instagram"}

    result = adapt_response(
        data,
        {"platform": "instagram", "social_post_channel_id": 456},
    )

    assert result == {
        "ok": True,
        "platform": "instagram",
        "social_post_channel_id": 456,
        "permalink": None,
        "raw": data,
        "metrics": EMPTY_METRICS,
    }


def test_adapt_response_measured_tolerates_non_dict_insights() -> None:
    result = adapt_response(
        {"status": "MEASURED", "platform": "instagram", "insights": "n/a"},
        IG_PAYLOAD,
    )

    assert result["metrics"] == EMPTY_METRICS


def test_adapt_response_views_prefers_views_even_when_zero() -> None:
    data = {
        "status": "MEASURED",
        "platform": "facebook",
        "insights": {"views": 0, "post_media_view": 99},
    }

    result = adapt_response(data, FB_PAYLOAD)

    assert result["metrics"]["views"] == 0


def test_adapt_response_views_falls_back_to_post_media_view() -> None:
    data = {
        "status": "MEASURED",
        "platform": "facebook",
        "insights": {"views": None, "post_media_view": 99},
    }

    result = adapt_response(data, FB_PAYLOAD)

    assert result["metrics"]["views"] == 99


def test_adapt_response_measured_uses_source_channel_id() -> None:
    result = adapt_response(
        {
            "status": "MEASURED",
            "platform": "instagram",
            "social_post_channel_id": 456,
        },
        {"platform": "instagram"},
    )

    assert result["social_post_channel_id"] == 456


def test_adapt_response_accepts_lowercase_measured_status() -> None:
    result = adapt_response(
        {"status": " measured ", "platform": "instagram"},
        IG_PAYLOAD,
    )

    assert result["ok"] is True


def test_adapt_response_passes_through_unknown_status() -> None:
    data = {"status": "PUBLISHED", "platform": "instagram", "raw": {"id": "1"}}

    result = adapt_response(data, IG_PAYLOAD)

    assert result == data
    assert result is not data


def test_adapt_response_does_not_mutate_measured_input() -> None:
    data = {
        "status": "MEASURED",
        "platform": "instagram",
        "like_count": 0,
        "insights": {"reach": 0, "raw": {"data": []}},
        "raw": {"data": []},
    }
    original = deepcopy(data)

    adapt_response(data, IG_PAYLOAD)

    assert data == original


def test_adapt_response_rejects_platform_mismatch() -> None:
    with pytest.raises(ValueError):
        adapt_response(
            {"status": "MEASURED", "platform": "facebook"},
            {"platform": "instagram", "social_post_channel_id": 456},
        )


def test_adapt_response_rejects_unsupported_platform() -> None:
    with pytest.raises(ValueError):
        adapt_response(
            {"status": "MEASURED", "platform": "tiktok"},
            {"platform": "tiktok", "social_post_channel_id": 1},
        )


def test_adapt_response_rejects_missing_platform() -> None:
    with pytest.raises(ValueError):
        adapt_response(
            {"status": "MEASURED"},
            {"social_post_channel_id": 456},
        )


@pytest.mark.parametrize("platform", [1, True, [], {}])
def test_adapt_response_rejects_invalid_platform_type(platform: object) -> None:
    with pytest.raises(ValueError):
        adapt_response(
            {"status": "MEASURED", "platform": platform},
            {"social_post_channel_id": 456},
        )


def test_adapt_response_requires_channel_id() -> None:
    with pytest.raises(ValueError):
        adapt_response(
            {"status": "MEASURED", "platform": "instagram"},
            {"platform": "instagram"},
        )


def test_adapt_response_rejects_channel_id_mismatch() -> None:
    with pytest.raises(ValueError):
        adapt_response(
            {
                "status": "MEASURED",
                "platform": "instagram",
                "social_post_channel_id": 1,
            },
            {"platform": "instagram", "social_post_channel_id": 2},
        )


@pytest.mark.parametrize("channel_id", ["", "   ", True, [], 1.5])
def test_adapt_response_rejects_invalid_channel_id(channel_id: object) -> None:
    with pytest.raises(ValueError):
        adapt_response(
            {
                "status": "MEASURED",
                "platform": "instagram",
                "social_post_channel_id": channel_id,
            },
            {"platform": "instagram"},
        )


def test_adapt_response_rejects_instagram_media_id_mismatch() -> None:
    with pytest.raises(ValueError):
        adapt_response(
            {"status": "MEASURED", "platform": "instagram", "media_id": "100"},
            {
                "platform": "instagram",
                "social_post_channel_id": 456,
                "meta_media_id": "200",
            },
        )


@pytest.mark.parametrize("media_id", ["", "   ", True, [], 1.5])
def test_adapt_response_rejects_invalid_media_id(media_id: object) -> None:
    with pytest.raises(ValueError):
        adapt_response(
            {"status": "MEASURED", "platform": "instagram", "media_id": media_id},
            {"platform": "instagram", "social_post_channel_id": 456},
        )


def test_adapt_response_rejects_facebook_target_id_mismatch() -> None:
    with pytest.raises(ValueError):
        adapt_response(
            {
                "status": "MEASURED",
                "platform": "facebook",
                "target_id": "999",
            },
            {
                "platform": "facebook",
                "social_post_channel_id": 457,
                "meta_post_id": "200",
                "meta_photo_id": "300",
            },
        )


def test_adapt_response_accepts_facebook_target_matching_photo_id() -> None:
    result = adapt_response(
        {"status": "MEASURED", "platform": "facebook", "target_id": "300"},
        {
            "platform": "facebook",
            "social_post_channel_id": 457,
            "meta_post_id": "200",
            "meta_photo_id": "300",
        },
    )

    assert result["ok"] is True


@pytest.mark.parametrize("target_id", ["", "   ", True, [], 1.5])
def test_adapt_response_rejects_invalid_target_id(target_id: object) -> None:
    with pytest.raises(ValueError):
        adapt_response(
            {
                "status": "MEASURED",
                "platform": "facebook",
                "target_id": target_id,
            },
            {"platform": "facebook", "social_post_channel_id": 457},
        )
