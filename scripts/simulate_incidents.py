#!/usr/bin/env python3
"""Simulación de incidentes (Fase 4) — solo biblioteca estándar.

Escenarios:
  normal       Flujo válido: login -> JWT -> /api/pagos (200), sin token (401),
               token alterado (401) y rol cliente en /api/admin (403).
  security     15 logins con credenciales incorrectas + 5 llamadas con token
               alterado => > 10 respuestas 401/403 en 1 min => Alerta 2 (FIRING).
  operational  8 llamadas a /api/error (HTTP 500) => > 5 errores 500 en 1 min
               => Alerta 1 (FIRING). Al dejar de llamar, la alerta se
               recupera sola y Grafana envía el RESOLVED a Telegram.

Uso:
  py scripts/simulate_incidents.py [--auth http://localhost:8001]
                                     [--api http://localhost:8002]
                                     [--scenario all|normal|security|operational]
                                     [--user cliente] [--password cliente123]
"""

import argparse
import json
import sys
import urllib.error
import urllib.request

results = {"expected": 0, "matched": 0}


def call(method, url, body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            return exc.code, json.loads(raw or "{}")
        except json.JSONDecodeError:
            return exc.code, {"raw": raw}
    except urllib.error.URLError as exc:
        print(f"✗ No se pudo contactar {url}: {exc.reason}")
        print("  ¿Está levantado el stack?  docker compose --profile observability up -d --build")
        sys.exit(2)


def expect(label, got, want):
    results["expected"] += 1
    ok = got == want
    results["matched"] += int(ok)
    print(f"  {'✓' if ok else '✗'} {label}: HTTP {got} (esperado {want})")
    return ok


def alter(token: str) -> str:
    """Altera la firma del JWT: debe ser rechazado con 401."""
    head, payload, sig = token.split(".")
    bad_sig = ("A" if sig[0] != "A" else "B") + sig[1:]
    return f"{head}.{payload}.{bad_sig}"


def scenario_normal(auth, api, user, password):
    print("\n== Escenario 1 · Flujo normal (login + JWT + API protegida) ==")
    status, body = call("POST", f"{auth}/auth/login", {"username": user, "password": password})
    expect("POST /auth/login correcto", status, 200)
    token = body.get("access_token", "")
    if not token:
        print(f"  ✗ Sin token en la respuesta: {body}")
        return None

    status, body = call("GET", f"{auth}/auth/verify", token=token)
    expect("GET /auth/verify con token válido", status, 200)
    print(f"    claims: sub={body.get('claims', {}).get('sub')} role={body.get('claims', {}).get('role')} exp={body.get('claims', {}).get('exp')}")

    status, _ = call("GET", f"{api}/api/pagos", token=token)
    expect("GET /api/pagos con token", status, 200)
    status, _ = call("POST", f"{api}/api/pagos", {"concepto": "Pago de prueba (simulación)", "monto": 10.50}, token=token)
    expect("POST /api/pagos con token", status, 201)
    status, _ = call("GET", f"{api}/api/pagos")
    expect("GET /api/pagos SIN token", status, 401)
    status, _ = call("GET", f"{api}/api/pagos", token=alter(token))
    expect("GET /api/pagos con firma alterada", status, 401)
    status, _ = call("GET", f"{api}/api/admin", token=token)
    expect("GET /api/admin con rol cliente (403 si user=cliente)", status, 403 if user == "cliente" else 200)
    return token


def scenario_security(auth, api, user):
    print("\n== Escenario 2 · Incidente de seguridad (fuerza bruta → Alerta 2) ==")
    print("  15 logins con contraseña incorrecta (deben ser 401):")
    codes = []
    for i in range(15):
        who = user if i % 3 else "usuario_inexistente"
        status, _ = call("POST", f"{auth}/auth/login", {"username": who, "password": f"clave_erronea_{i}"})
        codes.append(status)
    expect("15 intentos de login fallidos (401)", 401 if all(c == 401 for c in codes) else codes.count(401), 401)
    print("  5 llamadas con token alterado (deben ser 401):")
    status, body = call("POST", f"{auth}/auth/login", {"username": user, "password": "cliente123"})
    good = body.get("access_token", "")
    if good:
        codes = [call("GET", f"{api}/api/pagos", token=alter(good))[0] for _ in range(5)]
        expect("5 llamadas con firma alterada (401)", 401 if all(c == 401 for c in codes) else codes.count(401), 401)
    print("  → Total 401/403 en 1 min ≈ 20 (> 10): la Alerta 2 debe pasar a FIRING y llegar a Telegram.")


def scenario_operational(auth, api, user, password):
    print("\n== Escenario 3 · Incidente operativo (errores 500 → Alerta 1) ==")
    status, body = call("POST", f"{auth}/auth/login", {"username": user, "password": password})
    token = body.get("access_token", "")
    codes = [call("GET", f"{api}/api/error", token=token)[0] for _ in range(8)]
    expect("8 llamadas a /api/error (500)", 500 if all(c == 500 for c in codes) else codes.count(500), 500)
    print("  → 8 errores 500 en 1 min (> 5): la Alerta 1 debe pasar a FIRING en Telegram.")
    print("  → Al dejar de invocar /api/error y pasar la ventana de 1 min, Grafana enviará el RESOLVED.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--auth", default="http://localhost:8001")
    parser.add_argument("--api", default="http://localhost:8002")
    parser.add_argument("--scenario", choices=["all", "normal", "security", "operational"], default="all")
    parser.add_argument("--user", default="cliente")
    parser.add_argument("--password", default="cliente123")
    args = parser.parse_args()

    print(f"auth-service: {args.auth}")
    print(f"api-service:  {args.api}")

    if args.scenario in ("all", "normal"):
        scenario_normal(args.auth, args.api, args.user, args.password)
    if args.scenario in ("all", "security"):
        scenario_security(args.auth, args.api, args.user)
    if args.scenario in ("all", "operational"):
        scenario_operational(args.auth, args.api, args.user, args.password)

    print(f"\nResumen: {results['matched']}/{results['expected']} comprobaciones OK.")
    print("Verifica en Grafana (Alerting → Alert instances) y en el grupo de Telegram:")
    print("  - Alerta 2 (401/403) en FIRING tras el escenario de seguridad.")
    print("  - Alerta 1 (500) en FIRING tras el operativo y RESOLVED ~1-2 min después.")
    return 0 if results["matched"] == results["expected"] else 1


if __name__ == "__main__":
    sys.exit(main())
