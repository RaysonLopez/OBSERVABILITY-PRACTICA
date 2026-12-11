#!/usr/bin/env python3
"""Configura en Grafana el Contact Point de Telegram y la Notification Policy
(Fase 3) usando la API de provisioning.

¿Por qué por API y no por archivo YAML? En Grafana 12, el provisioning por
archivo convierte un chat_id numérico (p. ej. 123456789) a número JSON y la
validación del receptor Telegram lo rechaza ("cannot unmarshal number into
Config.chatid"), deteniendo el servicio de provisioning. Por API el chat_id
viaja como string JSON y funciona. Las reglas de alerta, la plantilla del
mensaje y el dashboard SÍ se aprovisionan por archivo (ver grafana/).

Uso:
  $env:TELEGRAM_BOT_TOKEN = "123456:AA..."
  $env:TELEGRAM_CHAT_ID   = "-1001234567890"
  py scripts/setup_grafana_alerting.py [--test]

  En Linux/EC2:  TELEGRAM_BOT_TOKEN=... TELEGRAM_CHAT_ID=... python3 scripts/setup_grafana_alerting.py --test
"""

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.request

CP_UID = "telegram-sre-uid"
CP_NAME = "Telegram-SRE-Ops"


def call(method, url, body=None, basic=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if basic:
        req.add_header("Authorization", "Basic " + base64.b64encode(basic.encode()).decode())
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode()
            return resp.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            return exc.code, json.loads(raw or "{}")
        except json.JSONDecodeError:
            return exc.code, {"raw": raw}
    except urllib.error.URLError as exc:
        print(f"✗ No se pudo contactar Grafana en {url}: {exc.reason}")
        sys.exit(2)


def _load_dotenv(path=".env"):
    """Carga KEY=VALUE de un .env local si la variable no está en el entorno."""
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
    except FileNotFoundError:
        pass


def main():
    _load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--grafana", default=os.getenv("GRAFANA_URL", "http://localhost:3000"))
    parser.add_argument("--user", default=os.getenv("GF_SECURITY_ADMIN_USER", "admin"))
    parser.add_argument("--password", default=os.getenv("GF_SECURITY_ADMIN_PASSWORD", "admin"))
    parser.add_argument("--bot-token", default=os.getenv("TELEGRAM_BOT_TOKEN", ""))
    parser.add_argument("--chat-id", default=os.getenv("TELEGRAM_CHAT_ID", ""))
    parser.add_argument("--test", action="store_true", help="Enviar mensaje de prueba de Telegram")
    args = parser.parse_args()

    if not args.bot_token or not args.chat_id:
        print("✗ Faltan TELEGRAM_BOT_TOKEN y/o TELEGRAM_CHAT_ID.")
        print("  Crea el bot con @BotFather (docs/grafana-telegram.md) y define las variables:")
        print('  $env:TELEGRAM_BOT_TOKEN = "123456:AA..."; $env:TELEGRAM_CHAT_ID = "-100..."')
        return 2

    basic = f"{args.user}:{args.password}"
    base = args.grafana.rstrip("/")

    # OJO: la API de provisioning espera UN receiver plano por POST
    # ({uid, name, type, settings}), no un objeto {name, receivers:[...]}.
    payload = {
        "uid": CP_UID,
        "name": CP_NAME,
        "type": "telegram",
        "disableResolveMessage": False,
        "settings": {
            "bottoken": args.bot_token,
            "chatid": str(args.chat_id),
            "disablewebpagepreview": "true",
            "message": '{{ template "fintech.telegram" . }}',
        },
    }

    status, body = call("POST", f"{base}/api/v1/provisioning/contact-points", payload, basic)
    if status in (200, 201, 202):
        print(f"✓ Contact Point '{CP_NAME}' creado (HTTP {status}).")
    elif status == 409:
        status, body = call("PUT", f"{base}/api/v1/provisioning/contact-points/{CP_UID}", payload, basic)
        print(f"✓ Contact Point '{CP_NAME}' actualizado (HTTP {status}).")
    else:
        print(f"✗ Crear contact point: HTTP {status} {body}")
        return 1

    policy = {
        # La política referencia al contact point por NOMBRE, no por UID.
        "receiver": CP_NAME,
        "group_by": ["alertname", "severity", "service_alert"],
        "group_wait": "10s",
        "group_interval": "1m",
        "repeat_interval": "1h",
        "routes": [],
    }
    status, body = call("PUT", f"{base}/api/v1/provisioning/policies", policy, basic)
    if status in (200, 201, 202):
        print("✓ Notification Policy: todo el árbol enruta a Telegram-SRE-Ops.")
    else:
        print(f"✗ Notification Policy: HTTP {status} {body}")
        return 1

    if args.test:
        # Grafana 12 no expone un endpoint REST estable de "test" para el
        # contact point: el botón Test de la UI usa una ruta interna. Aquí
        # verificamos que el receptor quedó registrado y te decimos cómo
        # probar el envío real (botón Test o simulando un incidente).
        status, body = call("GET", f"{base}/api/v1/provisioning/contact-points", None, basic)
        found = isinstance(body, list) and any(r.get("uid") == CP_UID for r in body)
        print(f"→ Verificación: contact point presente en Grafana = {found} (HTTP {status}).")
        print("  Para el envío de prueba: Alerting → Contact points → Telegram-SRE-Ops → Test,")
        print("  o ejecuta scripts/simulate_incidents.py y observa el mensaje en Telegram.")
        print("  (Con token de ejemplo, Telegram responderá 401: es el fallo esperado.)")
    print("\nListo. Ejecuta scripts/simulate_incidents.py y observa FIRING/RESOLVED en Telegram.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
