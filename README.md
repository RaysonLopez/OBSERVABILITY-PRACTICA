# Sistema Distribuido AWS + Observabilidad
## Identidad JWT (RS256) · API de Pagos protegida · Prometheus + Grafana · Alertas a Telegram

Arquitectura distribuida para una fintech académica:

- **auth-service** (puerto 8001): Servicio de Identidad propio. Emite JWT firmados con **RS256** (`POST /auth/login`), valida tokens (`GET /auth/verify`) y publica la llave pública en **JWKS** (`GET /.well-known/jwks.json`). Claims: `sub`, `username`, `role` (admin/cliente), `iss`, `aud`, `iat`, `exp`, `jti`.
- **api-service** (puerto 8002): API de Transacciones (`/api/pagos`, `/api/perfil`, `/api/admin`, `/api/error`). **No comparte secretos** con el servicio de identidad: valida la firma contra el JWKS público (mismo principio que API Gateway + Cognito), exige `Authorization: Bearer <token>`, rechaza expirados/alterados con **401** y roles insuficientes con **403**.
- Ambos exponen **`/metrics` Prometheus** (`http_requests_total{service,endpoint,method,status}`, histograma de latencia, `auth_login_attempts_total{result}`).
- **Prometheus** (9090) hace scraping cada 15 s. **Grafana** (3000) trae aprovisionados datasource, dashboard (5 paneles) y 3 reglas de alerta. Las alertas críticas se enrutan por **Notification Policy** a un **Contact Point de Telegram** con plantilla personalizada (incidente, severidad, servicio, valor).

```
Cliente ──login──► auth-service ──JWT RS256──► api-service ──► /api/pagos
                       │  JWKS público ▲            │
                       └── /metrics ───┴──► Prometheus ──► Grafana ──► Telegram (SRE)
```

## Inicio rápido (local o EC2)

Requisitos: Docker + Docker Compose v2.

```bash
cp .env.example .env        # cambia contraseñas y puertos si quieres
docker compose --profile observability up -d --build
docker compose ps           # auth, api, prometheus, grafana (healthy)
```

| Servicio     | URL                            | Credenciales demo            |
|--------------|--------------------------------|------------------------------|
| auth-service | http://localhost:8001/health   | admin / admin123 · cliente / cliente123 (variables `ADMIN_PASSWORD`, `CLIENTE_PASSWORD`) |
| api-service  | http://localhost:8002/health   | requiere JWT                   |
| Prometheus   | http://localhost:9090/targets  | sin auth (solo red interna)    |
| Grafana      | http://localhost:3000          | admin / admin (variables `GF_SECURITY_ADMIN_*`) |

Dashboard: **Grafana → Dashboards → Fintech → “Fintech · Identidad + API · Observabilidad”** (tasa de peticiones, errores 401/403, errores 500, latencia p95, intentos de login).

## Telegram (una sola vez)

1. Crea el bot con **@BotFather** y un grupo de operaciones; añade el bot al grupo (como admin si es supergrupo).
2. Pon `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID` en tu `.env` (ver [docs/grafana-telegram.md](docs/grafana-telegram.md)).
3. Registra el Contact Point y la política en Grafana:

```bash
python3 scripts/setup_grafana_alerting.py --test
```

En la UI: **Alerting → Contact points → Telegram-SRE-Ops → Test** debe enviar el mensaje de prueba al grupo.

## Simular los incidentes (Fase 4)

```bash
python3 scripts/simulate_incidents.py                # todo (login válido, fuerza bruta, 500)
python3 scripts/simulate_incidents.py --scenario security
python3 scripts/simulate_incidents.py --scenario operational
# En EC2/Linux también: ./scripts/simulate_incidents.sh all
```

| Escenario | Qué hace | Resultado esperado |
|---|---|---|
| Flujo normal | Login → JWT → `GET/POST /api/pagos` (200/201); sin token 401; firma alterada 401; cliente en `/api/admin` 403 | 10/10 comprobaciones OK |
| Seguridad | 15 logins incorrectos + 5 llamadas con token alterado | >10 respuestas 401/403 en 1 min → **Alerta 2 FIRING** en Telegram |
| Operativo | 8 llamadas a `/api/error` (HTTP 500) | >5 errores 500 en 1 min → **Alerta 1 FIRING**; al cesar, **RESOLVED** en 1–2 min |

## Reglas de alerta (Grafana → Alerting → Alert rules, carpeta *Fintech*)

| Regla | Condición (PromQL, ventana 1 min) | Severidad |
|---|---|---|
| Fintech · Errores HTTP 500 (API) | `sum(increase(http_requests_total{service="api-service",status="500"}[1m])) > 5` | critical |
| Fintech · Ataque de fuerza bruta (401/403) | `sum(increase(http_requests_total{status=~"401\|403"}[1m])) > 10` | critical |
| Fintech · Latencia p95 > 2 s (extra) | `histogram_quantile(0.95, sum(rate(http_request_duration_seconds_bucket[2m]))) > 2` sostenido 1 min | warning |

El mensaje de Telegram usa la plantilla `fintech.telegram` («🚨 ALERTA FIRING … Incidente / Severidad / Servicio afectado / Resumen / Valor») y su par «✅ RESOLVED».

## Despliegue en AWS (EC2)

Guía paso a paso (instancia, Docker, Security Group acotado, despliegue y evidencias): **[docs/aws-deploy.md](docs/aws-deploy.md)**. El mismo `docker-compose.yml` corre en EC2; los puertos 8001/8002/9090/3000 se abren **solo a tu IP** en el Security Group.

## Estructura

```
auth-service/            Servicio de Identidad (Flask + PyJWT RS256 + JWKS)
api-service/             API de Pagos protegida (valida contra JWKS)
prometheus/prometheus.yml
grafana/provisioning/    datasource, dashboard provider, reglas y plantilla
grafana/dashboards/      fintech-overview.json (5 paneles)
scripts/                 simulate_incidents.py/.sh · setup_grafana_alerting.py
docs/                    aws-deploy.md · grafana-telegram.md · INFORME_TECNICO.md (+ .pdf)
keys/                    llave RSA generada al primer arranque (gitignored, NO subir)
.env.example             plantilla de variables (nunca subir .env)
```

## Seguridad del repositorio

- Nunca subas `.env`, `keys/` (llave privada), tokens de Telegram ni claves AWS: ya están en `.gitignore`.
- La llave privada RSA se genera en el primer arranque de auth-service y persiste en `./keys` (montada de solo lectura en api-service, que ni siquiera la necesita: usa el JWKS).
- Cambia `ADMIN_PASSWORD`, `CLIENTE_PASSWORD` y `GF_SECURITY_ADMIN_PASSWORD` en cualquier despliegue real. Los usuarios demo son solo académicos.

## Verificación realizada (entorno local con Docker)

- Login/verify/pagos/roles: 200/201/401 (sin token, alterado, expirado) y 403 verificados.
- Prometheus: targets `up`; consultas de las alertas devuelven los incrementos esperados.
- Grafana: datasource, dashboard y 3 reglas aprovisionados; ambas reglas pasaron a **Alerting** al simular y volvieron a **Normal** al cesar (RESOLVED).
- Telegram: sin token real no hay entrega posible; con token dummy la API de Telegram responde 401 al intento de envío de Grafana, lo que confirma la ruta regla→política→contact point→Telegram. Con tu token real, el mismo flujo entrega FIRING/RESOLVED en el grupo.

## Ejecución sin Docker (desarrollo)

```bash
py -m venv .venv && .venv\Scripts\pip install -r auth-service/requirements.txt -r api-service/requirements.txt
# Terminal 1: py auth-service/app.py
# Terminal 2: $env:AUTH_JWKS_URL='http://localhost:8001/.well-known/jwks.json'; py api-service/app.py
py scripts/simulate_incidents.py
```
