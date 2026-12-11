# Fase 3 — Bot de Telegram y alertas en Grafana

## 1. Crear el bot con @BotFather

1. En Telegram, abre **@BotFather** → envía `/newbot`.
2. Nombre visible: p. ej. `Fintech SRE Alerts`; usuario: p. ej. `fintech_sre_bot` (debe terminar en `bot`).
3. BotFather responde con el **Bot API Token** (formato `123456789:AA...`). Guárdalo: es un secreto.
4. Crea (o usa) el **grupo de operaciones** y añade el bot. Si es supergrupo, dale permisos de administrador para que pueda publicar. **Envía un mensaje al grupo** (cualquier miembro) para que el bot “vea” el chat.

## 2. Obtener el Chat ID

Envíale un mensaje al grupo y luego abre en el navegador:

```
https://api.telegram.org/bot<TOKEN>/getUpdates
```

Busca `"chat":{"id": -1001234567890, ...}` — ese número (para supergrupos empieza por `-100`) es tu `TELEGRAM_CHAT_ID`. Para un chat privado, el id es tu user id numérico. También funciona un canal público con `@nombredelcanal` en algunos casos.

## 3. Configurar las variables

En `.env` (copiado de `.env.example`):

```ini
TELEGRAM_BOT_TOKEN=123456789:AA...
TELEGRAM_CHAT_ID=-1001234567890
```

## 4. Registrar el Contact Point y la Notification Policy

Con el stack levantado (`docker compose --profile observability up -d --build`):

```bash
python3 scripts/setup_grafana_alerting.py --test
# Windows/PowerShell: py scripts/setup_grafana_alerting.py --test  (lee el .env si está en la raíz)
```

El script crea vía la API de provisioning de Grafana:

- **Contact Point** `Telegram-SRE-Ops` (tipo Telegram, `disableResolveMessage: false` para recibir también el RESOLVED).
- **Notification Policy raíz** enrutando todo a ese contact point, agrupando por `alertname/severity/service_alert` (espera 10 s, intervalo 1 min, repetición 1 h).

Equivalente manual en la UI (es el procedimiento del enunciado): **Alerting → Contact points → + Add contact point → Telegram** → pegar Bot API Token y Chat ID → **Test**. Debe llegar el mensaje de prueba al grupo.

> **Nota técnica (Grafana 12):** el provisioning por *archivo* de este contact point falla porque Grafana convierte el chat_id numérico a número JSON y el receptor Telegram exige string (el servicio de provisioning se detiene). Por eso el registro se hace por API (`scripts/setup_grafana_alerting.py`), donde el chat_id viaja como string. Las **reglas**, la **plantilla** y el **dashboard** sí se aprovisionan por archivo. La referencia del YAML equivalente queda en `grafana/provisioning/alerting/contact-points.yml.example`.

## 5. Plantilla del mensaje

La plantilla `fintech.telegram` (en `grafana/provisioning/alerting/templates.yml`, aprovisionada por archivo) produce:

```
🚨 *ALERTA FIRING*
*Incidente:* Fintech · Ataque de fuerza bruta (401/403)
*Severidad:* critical
*Servicio afectado:* auth-service + api-service
*Resumen:* Más de 10 respuestas 401/403 en 1 minuto: posible fuerza bruta…
*Iniciada:* 2026-12-11T…
*Valor B:* 1
```

y su versión `✅ *RESOLVED*` al recuperarse. El «Valor B» es el resultado de la expresión de umbral de la regla.

## 6. Verificación

```bash
python3 scripts/simulate_incidents.py --scenario security     # Alerta 2 → FIRING en Telegram
python3 scripts/simulate_incidents.py --scenario operational   # Alerta 1 → FIRING; RESOLVED ~1-2 min después
```

En Grafana: **Alerting → Alert instances** (estado Alerting/Normal) y en el grupo de Telegram quedan los mensajes FIRING y RESOLVED con marca de tiempo. Haz captura de ambos para el informe.

Solución de problemas:

- *El test no llega*: revisa token (sin espacios), que el bot es miembro del grupo y que enviaste un mensaje al grupo antes de pedir el Chat ID; prueba `getUpdates` de nuevo.
- *Llega solo FIRING*: confirma `disableResolveMessage: false` en el contact point (el script ya lo pone).
- *No se dispara*: en Prometheus verifica `sum(increase(http_requests_total{status=~"401|403"}[1m]))` tras simular; la regla evalúa cada 30 s.
