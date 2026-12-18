# Payloads n8n para publicacion y metricas

Este documento define el contrato entre el backend del dashboard FASA Social y
n8n. El dashboard no llama Meta Graph API directamente: el backend envia
payloads a n8n, n8n publica o mide en Meta, y el backend persiste la respuesta
operativa para auditoria.

Los ejemplos usan valores ficticios y no contienen tokens, cookies ni secretos.
Las credenciales de Meta, FTP y n8n deben vivir en variables de entorno o en el
vault/credenciales de n8n.

## Endpoints

- `POST /webhook/fasa/instagram/publish`
- `POST /webhook/fasa/facebook/publish`
- `POST /webhook/fasa/instagram/metrics`
- `POST /webhook/fasa/facebook/metrics`

## Publicacion Instagram

Objetivo: publicar una pieza aprobada en Instagram a partir de una URL publica
de imagen/video y devolver los IDs/permalink generados por Meta.

Request esperado:

```json
{
  "request_id": "post-channel-123-instagram-2026-06-22T15:00:00Z",
  "social_post_id": 123,
  "social_post_channel_id": 456,
  "piece_id": "FASA-2026-0001",
  "platform": "instagram",
  "public_url": "https://static.example.com/fasa/pieza-0001.jpg",
  "message": "Oferta especial de herramientas.",
  "hashtags": "#FASA #Herramientas",
  "scheduled_for": "2026-06-22T15:00:00Z"
}
```

Response exitosa esperada:

```json
{
  "ok": true,
  "platform": "instagram",
  "social_post_channel_id": 456,
  "meta_media_id": "17890000000000000",
  "permalink": "https://www.instagram.com/p/example/",
  "published_at": "2026-06-22T15:01:10Z",
  "raw": {
    "id": "17890000000000000"
  }
}
```

Response con error esperada:

```json
{
  "ok": false,
  "platform": "instagram",
  "social_post_channel_id": 456,
  "error_code": "META_PUBLISH_ERROR",
  "message": "Meta rechazo la publicacion.",
  "retryable": true,
  "raw": {
    "error": {
      "type": "OAuthException",
      "code": 190
    }
  }
}
```

Campos que el backend debe persistir: `status`, `published_at`,
`meta_media_id`, `permalink`, `last_error` y `raw_publish_response`.

## Publicacion Facebook

Objetivo: publicar una pieza aprobada en Facebook Page y devolver los IDs de
foto/post generados por Meta.

Request esperado:

```json
{
  "request_id": "post-channel-123-facebook-2026-06-22T15:00:00Z",
  "social_post_id": 123,
  "social_post_channel_id": 457,
  "piece_id": "FASA-2026-0001",
  "platform": "facebook",
  "public_url": "https://static.example.com/fasa/pieza-0001.jpg",
  "message": "Oferta especial de herramientas. Consultanos por stock.",
  "hashtags": "#FASA",
  "scheduled_for": "2026-06-22T15:00:00Z"
}
```

Response exitosa esperada:

```json
{
  "ok": true,
  "platform": "facebook",
  "social_post_channel_id": 457,
  "meta_photo_id": "100000000000001",
  "meta_post_id": "200000000000001_100000000000001",
  "permalink": "https://www.facebook.com/example/posts/100000000000001",
  "published_at": "2026-06-22T15:01:20Z",
  "raw": {
    "id": "100000000000001",
    "post_id": "200000000000001_100000000000001"
  }
}
```

Response con error esperada:

```json
{
  "ok": false,
  "platform": "facebook",
  "social_post_channel_id": 457,
  "error_code": "META_PUBLISH_ERROR",
  "message": "No se pudo publicar en la pagina.",
  "retryable": true,
  "raw": {
    "error": {
      "message": "Unsupported post request"
    }
  }
}
```

Campos que el backend debe persistir: `status`, `published_at`,
`meta_photo_id`, `meta_post_id`, `permalink`, `last_error` y
`raw_publish_response`.

## Metricas Instagram

Objetivo: obtener metricas disponibles para una publicacion Instagram ya
publicada. Algunas metricas pueden faltar por permisos, tipo de media o ventana
de disponibilidad.

Request esperado:

```json
{
  "request_id": "metrics-channel-456-2026-06-23T15:00:00Z",
  "social_post_channel_id": 456,
  "platform": "instagram",
  "meta_media_id": "17890000000000000",
  "published_at": "2026-06-22T15:01:10Z",
  "measured_at": "2026-06-23T15:00:00Z"
}
```

Response exitosa esperada:

```json
{
  "ok": true,
  "platform": "instagram",
  "social_post_channel_id": 456,
  "measured_at": "2026-06-23T15:00:02Z",
  "metrics": {
    "likes": 38,
    "comments": 4,
    "shares": 2,
    "saves": 6,
    "reach": 1200,
    "impressions": 1500,
    "engagements": 50
  },
  "missing_metrics": ["reactions"],
  "raw": {
    "data": []
  }
}
```

Response con error esperada:

```json
{
  "ok": false,
  "platform": "instagram",
  "social_post_channel_id": 456,
  "error_code": "META_METRICS_ERROR",
  "message": "Meta no devolvio metricas para el media indicado.",
  "retryable": true,
  "raw": {
    "error": {
      "code": 100
    }
  }
}
```

Campos que el backend debe persistir: una fila en `social_metric_snapshots` con
`measured_at`, metricas disponibles, valores ausentes como `null` y
`raw_metrics_response`.

## Metricas Facebook

Objetivo: obtener metricas disponibles para una publicacion Facebook ya
publicada. Las metricas pueden variar segun permisos y tipo de post.

Request esperado:

```json
{
  "request_id": "metrics-channel-457-2026-06-23T15:00:00Z",
  "social_post_channel_id": 457,
  "platform": "facebook",
  "meta_post_id": "200000000000001_100000000000001",
  "meta_photo_id": "100000000000001",
  "published_at": "2026-06-22T15:01:20Z",
  "measured_at": "2026-06-23T15:00:00Z"
}
```

Response exitosa esperada:

```json
{
  "ok": true,
  "platform": "facebook",
  "social_post_channel_id": 457,
  "measured_at": "2026-06-23T15:00:03Z",
  "metrics": {
    "likes": 12,
    "comments": 3,
    "shares": 1,
    "reactions": 18,
    "reach": 980,
    "impressions": 1300,
    "engagements": 34
  },
  "missing_metrics": ["saves"],
  "raw": {
    "data": []
  }
}
```

Response con error esperada:

```json
{
  "ok": false,
  "platform": "facebook",
  "social_post_channel_id": 457,
  "error_code": "META_METRICS_ERROR",
  "message": "No se pudieron obtener metricas del post.",
  "retryable": true,
  "raw": {
    "error": {
      "message": "Permissions error"
    }
  }
}
```

Campos que el backend debe persistir: una fila en `social_metric_snapshots` con
`measured_at`, metricas disponibles, valores ausentes como `null` y
`raw_metrics_response`.

## Idempotencia y duplicados

- `request_id` debe ser estable por intento logico y canal.
- n8n debe tratar `request_id` y `social_post_channel_id` como claves de
  idempotencia para evitar publicar dos veces el mismo canal.
- Si n8n detecta que el canal ya fue publicado, debe responder `ok: true` con
  los IDs existentes cuando los tenga, o `ok: false` con un error no retryable
  si no puede reconstruirlos con seguridad.
- El backend no debe reintentar publicaciones con `meta_media_id`,
  `meta_post_id` o `meta_photo_id` ya persistidos salvo operacion manual
  explicita.
- Las metricas son append-only: cada medicion crea un snapshot nuevo. Si una
  metrica falta, se guarda `null` y se conserva la respuesta cruda.

## Variables de entorno esperadas

Los nombres concretos pueden ajustarse por ambiente, pero el contrato requiere:

- URL base o webhook path de n8n para cada endpoint.
- Token/API key interno para invocar n8n, si se protege el webhook.
- Credenciales Meta guardadas en n8n, no en el dashboard.
- Configuracion FTP/hosting guardada en n8n o en el servicio responsable del
  upload, no en ejemplos versionados.

Los ejemplos versionados deben usar dominios y IDs ficticios. Nunca incluir
tokens reales, cookies, secretos Meta, credenciales FTP ni passwords MySQL.

## Contrato backend de seguimiento (24/72/168 h)

El backend expone dos endpoints internos de seguimiento. n8n dispara la
recoleccion y el dashboard consume el estado de cada pieza publicada.

### POST /metrics/collect

Disparado por n8n. Requiere el secreto compartido en el header
`X-Metrics-Secret` (o `Authorization: Bearer <secreto>`). El secreto se lee de
`METRICS_COLLECT_SECRET`; si no esta configurado el endpoint responde `503` y
con un secreto invalido responde `401`.

El backend arma los cortes de seguimiento desde `published_at` de cada canal
publicado, solo para 24, 72 y 168 horas. Para cada ventana vencida llama al
webhook n8n de metricas del canal (Instagram o Facebook) usando el contrato de
este documento y persiste el snapshot devuelto.

Reglas operativas:

- Una ventana se captura una sola vez. Las ventanas ya capturadas no se repiten.
- Los reclamos son atomicos y tienen lease: dos ejecuciones concurrentes no
  procesan la misma ventana. Un reclamo vencido puede recuperarse.
- La tolerancia tardia es acotada (`METRICS_LATE_TOLERANCE_HOURS`, 2 h por
  defecto). Si una ventana quedo fuera de esa tolerancia se marca `missed` y no
  se rellena el pasado.
- Un fallo del webhook marca la ventana `error` y se reintenta en la proxima
  ejecucion hasta `METRICS_MAX_ATTEMPTS`. Un error no retryable no se reintenta.
- La respuesta cruda se sanitiza (tokens, secretos, cookies y claves sensibles
  se reemplazan) y se acota antes de guardarse.

Respuesta:

```json
{
  "ok": false,
  "claimed": 2,
  "captured": 1,
  "errors": 1,
  "missed": 0,
  "windows": [
    {
      "window_id": 10,
      "channel_id": 456,
      "hours": 24,
      "status": "captured",
      "error": null
    },
    {
      "window_id": 11,
      "channel_id": 457,
      "hours": 24,
      "status": "error",
      "error": "Meta metrics unavailable"
    }
  ]
}
```

`ok` es `true` solo cuando no hubo errores en la ejecucion.

### GET /metrics/tracking

Devuelve una lista JSON directa, una fila por pieza/canal publicado, con las
tres ventanas de seguimiento. Las metricas no disponibles se devuelven como
`null`.

```json
[
  {
    "piece_id": "FASA-2026-0001",
    "title": "Oferta de herramientas",
    "platform": "instagram",
    "media_type": "image",
    "published_at": "2026-06-22T15:01:10Z",
    "permalink": "https://www.instagram.com/p/example/",
    "windows": [
      {
        "hours": 24,
        "due_at": "2026-06-23T15:01:10Z",
        "status": "captured",
        "captured_at": "2026-06-23T15:05:02Z",
        "views": 1500,
        "reach": 1200,
        "likes": 38,
        "reactions": null,
        "comments": 4,
        "shares": 2,
        "saves": 6,
        "engagements": 50,
        "impressions": 1500
      },
      {
        "hours": 72,
        "due_at": "2026-06-25T15:01:10Z",
        "status": "pending",
        "captured_at": null,
        "views": null,
        "reach": null,
        "likes": null,
        "reactions": null,
        "comments": null,
        "shares": null,
        "saves": null,
        "engagements": null,
        "impressions": null
      }
    ]
  }
]
```

`media_type` es `video` cuando el asset asociado es de tipo video y `image` en
el resto de los casos. `status` de cada ventana es `pending`, `due`, `missed`,
`captured` o `error`.

### Variables de entorno del seguimiento

- `METRICS_COLLECT_SECRET`: secreto compartido con n8n para `POST /metrics/collect`.
- `METRICS_LATE_TOLERANCE_HOURS`: tolerancia tardia maxima, 2 por defecto.
- `METRICS_MAX_ATTEMPTS`: reintentos maximos por ventana, 3 por defecto.
- `METRICS_CLAIM_LEASE_MINUTES`: lease del reclamo concurrente, 15 por defecto.
- `METRICS_MAX_WINDOWS_PER_RUN`: tope de ventanas por ejecucion, 100 por defecto.
- `N8N_INSTAGRAM_METRICS_WEBHOOK_URL`: webhook de metricas Instagram.
- `N8N_FACEBOOK_METRICS_WEBHOOK_URL`: webhook de metricas Facebook.
- `N8N_WEBHOOK_TOKEN`: token interno opcional para invocar n8n.
- `N8N_WEBHOOK_TIMEOUT_SECONDS`: timeout de los webhooks n8n, 30 por defecto.
