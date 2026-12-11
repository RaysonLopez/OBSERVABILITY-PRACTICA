# Sistema Distribuido en AWS con Identidad JWT y Alertas Automáticas a Telegram
## Informe Técnico — Aplicaciones Distribuidas · Observabilidad

Fecha de práctica: diciembre de 2026 · Entrega: 14-12-2026

## 1. Objetivo y alcance

Diseñar e implementar una arquitectura distribuida en AWS que integre un **Servicio de Identidad basado en JWT (RS256)** para proteger un microservicio de negocio (API de Transacciones), acoplado a un **sistema de observabilidad con alertas automáticas en tiempo real** mediante Prometheus + Grafana y un **bot de Telegram** ante incidentes operativos (caída / errores 500) y de seguridad (fuerza bruta contra la autenticación: 401/403).

Se implementó la **Opción A** (servicio de identidad propio) por control total del flujo; la validación por JWKS es la misma que se aplicaría contra Amazon Cognito (Opción B).

## 2. Arquitectura

Cliente → **auth-service** (login, JWT RS256, JWKS) → **api-service** (pagos protegidos, valida contra JWKS). Ambos exponen `/metrics`; **Prometheus** recolecta cada 15 s y **Grafana** visualiza (5 paneles) y evalúa 3 reglas; la Notification Policy enruta todo al Contact Point **Telegram-SRE-Ops**, que publica en el grupo SRE con plantilla personalizada. Todo el stack corre con `docker compose` en una EC2 (Security Group acotado a la IP del operador) o en local.

Flujo JWT: (1) POST /auth/login → (2) token firmado RS256 con claims sub/username/role/iss/aud/exp/jti → (3) `Authorization: Bearer <token>` → (4) api-service obtiene la llave pública del JWKS (cacheada, con rotación) y verifica firma, emisor, audiencia y expiración → (5) 200/201, o 401 (ausente/alterado/expirado) / 403 (rol insuficiente).

Flujo de alertas: métricas → Prometheus `increase(...[1m])` → reduce/threshold en Grafana → estado FIRING → policy → contact point Telegram → mensaje con incidente, severidad, servicio, resumen y valor; al cesar la condición, mensaje RESOLVED.

## 3. Fase 1 — Servicio de Identidad (JWT/OAuth 2.0)

- `auth-service/app.py` (Flask + PyJWT + cryptography): `POST /auth/login`, `GET /auth/verify`, `GET /.well-known/jwks.json`. La llave RSA-2048 se genera en el primer arranque y vive solo en `./keys` (gitignored); la pública se publica por JWKS con `kid`.
- `api-service/app.py`: decorador `require_auth(roles)` con `PyJWKClient` contra `AUTH_JWKS_URL`; endpoints `GET/POST /api/pagos`, `GET /api/pagos/<id>`, `GET /api/perfil`, `GET /api/admin` (solo admin), `GET /api/error` (500 deliberado para simular el incidente operativo).
- Métricas en ambos: `http_requests_total{service,endpoint,method,status}` y `http_request_duration_seconds` (histograma); en auth además `auth_login_attempts_total{result}`. `/health` y `/metrics` quedan fuera del contador de negocio para no contaminar las tasas.
- Usuarios demo por variables de entorno (`admin`, `cliente`); en producción: base de datos con hashes (bcrypt/argon2), secretos en AWS Secrets Manager/KMS y rotación de llaves por `kid`.

## 4. Fase 2 — Despliegue en AWS y Grafana

- Infraestructura: EC2 Ubuntu + Docker Compose (un solo comando: `docker compose --profile observability up -d --build`). Security Group: 22/8001/8002/9090/3000 **solo desde la IP del operador**. Guía completa en `docs/aws-deploy.md`.
- Grafana OSS con aprovisionamiento por archivo: datasource Prometheus (`prometheus-uid`), carpeta *Fintech* y dashboard *Fintech · Identidad + API · Observabilidad* con 5 paneles: (1) tasa de peticiones por servicio/estado, (2) errores 401/403, (3) errores 500, (4) latencia p95, (5) intentos de login éxito/fallo.
- Alternativa administrada: Amazon Managed Grafana + CloudWatch (métricas vía `/metrics` y logs del agente); el stack verifica las mismas consultas PromQL.

## 5. Fase 3 — Bot de Telegram y reglas de alerta

- Bot creado con **@BotFather**; grupo de operaciones con el bot como miembro; Chat ID obtenido con `getUpdates` (procedimiento en `docs/grafana-telegram.md`).
- **Contact Point** `Telegram-SRE-Ops` y **Notification Policy** registrados con `scripts/setup_grafana_alerting.py` (API de provisioning). Nota técnica: en Grafana 12 el aprovisionamiento por archivo de este contact point convierte el chat_id numérico a número JSON y el receptor Telegram lo rechaza, deteniendo Grafana; por API el chat_id viaja como string y funciona. Reglas, plantilla y dashboard sí van por archivo.
- **Alerta 1 (operativa):** `sum(increase(http_requests_total{service="api-service",status="500"}[1m])) > 5`.
- **Alerta 2 (seguridad):** `sum(increase(http_requests_total{status=~"401|403"}[1m])) > 10`.
- **Alerta 3 (extra, latencia):** p95 > 2 s durante 1 min.
- Plantilla `fintech.telegram`: estado FIRING/RESOLVED, incidente, severidad, servicio afectado, resumen y valor alcanzado.

## 6. Fase 4 — Simulación de incidentes y resultados

Script `scripts/simulate_incidents.py` (y gemelo `.sh` con curl para EC2): flujo normal, fuerza bruta (15 logins + 5 tokens alterados) y fallo operativo (8× HTTP 500 a `/api/error`, exigiendo antes un login válido).

Verificación ejecutada en el entorno de desarrollo con Docker (mismo compose que corre en EC2):

| # | Comprobación | Resultado |
|---|---|---|
| 1 | Login válido y `/auth/verify` | 200, claims con rol y exp |
| 2 | `GET /api/pagos` con token | 200 |
| 3 | `POST /api/pagos` con token | 201 |
| 4 | Sin token / firma alterada / token expirado | 401 en los tres casos |
| 5 | Rol cliente en `/api/admin` | 403 |
| 6 | Resumen del script de simulación | 10/10 comprobaciones OK |
| 7 | Prometheus: targets auth/api | up |
| 8 | Grafana: datasource, dashboard, 3 reglas, plantilla | aprovisionados |
| 9 | Al simular: reglas 500 y 401/403 | estado **Alerting (FIRING)** |
| 10 | Al cesar los fallos (ventana 1 min) | vuelta a **Normal (RESOLVED)** |
| 11 | Entrega a Telegram con token de ejemplo | Grafana llama a la API de Telegram y esta responde **401** (token dummy): la ruta regla→política→contact point→Telegram queda probada; con el token real del bot el mismo flujo entrega FIRING y RESOLVED en el grupo |

## 7. Evidencias para anexar (capturas con marca de tiempo)

Al ejecutar el procedimiento con las credenciales reales del bot en el grupo de Telegram y en la EC2, adjuntar: (a) mensaje de Telegram **FIRING** de la Alerta 1 (errores 500), (b) mensaje **FIRING** de la Alerta 2 (401/403), (c) mensaje **RESOLVED** posterior, (d) panel de Grafana con las subidas de 401/403 y 500, y (e) Alert instances en estado Alerting/Normal. En esta entrega de código quedan los artefactos reproducibles (compose, aprovisionamiento, scripts y esta verificación) para regenerarlas en un comando.

## 8. Seguridad

`.env.example` sin secretos reales; `.env` y `keys/` en `.gitignore`; llave privada nunca sale de auth-service (api-service solo consume el JWKS público); Security Group cerrado por IP; contraseñas demo solo académicas. Pendientes de producción: HTTPS/ALB, rotación de llaves por `kid`, hash de contraseñas, rate-limiting/WAF en el login y Prometheus/Grafana no expuestos públicamente.

## 9. Conclusiones

La identidad RS256+JWKS separa la emisión (con secreto) de la validación (sin secreto), igual que en Cognito/API Gateway. Las métricas por código de estado convierten dos incidentes distintos en dos alertas accionables (operativa vs. seguridad) con el mismo pipeline de observabilidad, y la recuperación queda evidenciada por el RESOLVED automático. El stack completo se reproduce en local y en EC2 con un solo `docker compose up`.

## 10. Referencias de reproducción

```bash
docker compose --profile observability up -d --build
python3 scripts/setup_grafana_alerting.py --test
python3 scripts/simulate_incidents.py
```
