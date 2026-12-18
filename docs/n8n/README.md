# Seguimiento de Instagram y Facebook

## Antes de activar

1. Aplicar la migración `20260622_0002` según [el procedimiento de despliegue](../deploy-migrations.md).
   Restringir el acceso al dashboard y a `GET /metrics/tracking` en el proxy interno.
   Esa ruta de lectura sigue el esquema de acceso del resto del dashboard.
2. Configurar en el backend las URL completas de los webhooks activos de n8n.
   `N8N_INSTAGRAM_METRICS_WEBHOOK_URL` termina en `/webhook/fasa/instagram/metrics`
   y `N8N_FACEBOOK_METRICS_WEBHOOK_URL` en `/webhook/fasa/facebook/metrics`.
   Usar `N8N_WEBHOOK_TOKEN` solo si los webhooks requieren `X-N8N-Token`.
   Nunca usar la clave administrativa de n8n ni los tokens de Meta.
3. Verificar los dos canales con resultados de publicaciones ya existentes.
   Reenviar solo el resultado al importador. No ejecutar de nuevo la publicación.
   Comprobar en la respuesta de recolección que `errors` sea cero y en el
   historial que cada canal figure una sola vez por pieza.

## Interpretación

Los cortes de 24, 72 y 168 horas parten de `published_at`, con fecha y zona
horaria. Cada medición es acumulada. Comparar piezas a la misma edad, sin sumar
los tres cortes. La fecha efectiva aparece en `captured_at`. La tolerancia
predeterminada es de dos horas (`METRICS_LATE_TOLERANCE_HOURS`). Hay hasta
tres intentos para fallos transitorios. Una ventana vencida sin medición no
se reconstruye con datos actuales. Un error persistente requiere revisar la
ejecución del webhook y los permisos del canal.

El adaptador acepta [el contrato de la API](../n8n-payloads.md) y los resultados
`MEASURED` del flujo operativo. Las visualizaciones provienen de
`insights.views` en Instagram y `insights.post_media_view` en Facebook.
Alcance, impresiones y vistas son métricas distintas. Si falta un dato, queda
sin valor. El puente cubre imágenes y videos que reporta el scheduler. Las
publicaciones hechas fuera del flujo requieren importar su resultado.

Estos archivos conectan n8n con el backend FASA Social. No contienen secretos:
el secreto compartido vive en una credencial de n8n y en el entorno del backend.

## Archivos

- `metrics-collect-15min.json`: workflow importable e inactivo. Se dispara cada
  15 minutos y hace `POST /metrics/collect`.
- `metrics-published-forward.fragment.json`: nodo HTTP para enviar el resultado
  del scheduler a `POST /metrics/published`.

## Autenticacion

Ambos endpoints usan el mismo secreto compartido:

- Header: `X-Metrics-Secret`
- Valor: la variable `METRICS_COLLECT_SECRET` del backend.

En n8n crear una credencial **Header Auth** llamada `FASA Metrics API`:

- Name: `X-Metrics-Secret`
- Value: el valor de `METRICS_COLLECT_SECRET` (pedirlo al vault o al responsable del
  entorno; nunca escribirlo en este repositorio).

El backend responde:

- `401` si falta el header o el valor no coincide.
- `503` si el backend no tiene `METRICS_COLLECT_SECRET` configurada.

`METRICS_COLLECT_SECRET` se configura en el entorno del backend (por ejemplo en
`/run/secrets/fasa-social.env`), no en n8n ni en archivos versionados.

## Workflow de recoleccion cada 15 minutos

1. En n8n: **Workflows -> Import from File** y elegir
   `metrics-collect-15min.json`.
2. Abrir el nodo `POST /metrics/collect` y seleccionar la credencial
   `FASA Metrics API`. Si el import muestra `REEMPLAZAR_CREDENTIAL_ID`, crear o
   elegir la credencial real.
3. Ajustar la URL. El JSON usa `http://backend:8000/metrics/collect`, valido si
   n8n comparte la red Docker del backend. Si n8n corre en otro host, cambiarla
   por la URL HTTPS interna alcanzable, con el prefijo `/api` si pasa por nginx.
4. El workflow se importa **inactivo**. Probarlo con **Execute Workflow** y
   activarlo cuando el backend responda `200` y el cuerpo indique `ok: true`.

## Fragmento para /metrics/published

El scheduler publica en Meta y luego reporta el resultado al backend. El
fragmento `metrics-published-forward.fragment.json` es el nodo HTTP que hace
ese envio:

1. Pegarlo en el workflow del scheduler como **rama lateral**, despues del
   resultado exitoso de la publicacion.
2. Conectarle la salida del nodo que tiene el resultado del scheduler.
3. Seleccionar la credencial `FASA Metrics API`.
4. Ajustar la URL igual que en el workflow de recoleccion.
5. Dejarlo con **On Error -> Continue (using regular output)** (en versiones
   viejas de n8n: **Continue On Fail**). Asi un fallo del puente no marca la
   publicacion como fallida ni corta el flujo principal.

El body se envia como JSON con `{{ JSON.stringify($json) }}`. Si el scheduler
arma otro objeto, mapear explicitamente los campos del contrato.

### Contrato del resultado

```json
{
  "status": "PUBLISHED",
  "piece_id": "FASA-2026-0001",
  "media_type": "image",
  "image_url": "https://static.example.com/fasa/pieza-0001.jpg",
  "video_url": null,
  "instagram_status": "PUBLISHED",
  "instagram_media_id": "17890000000000000",
  "facebook_status": "PUBLISHED",
  "facebook_post_id": "200000000000001_100000000000001",
  "facebook_photo_id": "100000000000001",
  "facebook_video_id": null,
  "published_at": "2026-06-22T15:01:10-03:00"
}
```

Reglas del import:

- `published_at` debe incluir zona horaria; el backend lo guarda en UTC.
- `piece_id` identifica el `SocialPost`. Si no existe se crea; si existe se
  reutiliza.
- La imagen o el video se asocian a un `SocialAsset` por URL publica.
- `instagram_status` y `facebook_status` aceptan `PUBLISHED` o `SKIPPED`. Solo
  `PUBLISHED` crea/actualiza el canal.
- Es idempotente: reintentar el mismo resultado no duplica post, asset ni canal,
  y no pisa IDs de Meta ya guardados.

## Prueba manual

Con el backend levantado y `METRICS_COLLECT_SECRET` definida:

```bash
curl -X POST http://localhost:8000/metrics/published \
  -H "Content-Type: application/json" \
  -H "X-Metrics-Secret: REEMPLAZAR_POR_METRICS_COLLECT_SECRET" \
  -d @payload-ejemplo.json
```

No usar secretos reales en ejemplos, capturas ni commits.
