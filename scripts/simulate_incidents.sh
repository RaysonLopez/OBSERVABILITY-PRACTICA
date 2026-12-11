#!/usr/bin/env bash
# Simulación de incidentes con curl (Fase 4) — para EC2/Linux.
# Uso:  ./scripts/simulate_incidents.sh [all|normal|security|operational]
# Variables: AUTH_URL, API_URL, USER, PASSWORD (valores por defecto abajo).
set -u

AUTH_URL="${AUTH_URL:-http://localhost:8001}"
API_URL="${API_URL:-http://localhost:8002}"
USER="${USER:-cliente}"
PASSWORD="${PASSWORD:-cliente123}"
SCENARIO="${1:-all}"

token() { # $1=usuario $2=clave -> access_token (usa python3 si existe)
  curl -s -X POST "$AUTH_URL/auth/login" -H 'Content-Type: application/json' \
    -d "{\"username\":\"$1\",\"password\":\"$2\"}" \
  | python3 -c "import sys,json;print(json.load(sys.stdin).get('access_token',''))" 2>/dev/null
}

alter() { # altera el primer carácter de la firma JWT
  local t="$1" head payload sig
  head="${t%%.*}"; rest="${t#*.}"; payload="${rest%%.*}"; sig="${rest#*.}"
  local first="${sig:0:1}"; local repl="A"; [ "$first" = "A" ] && repl="B"
  echo "$head.$payload.$repl${sig:1}"
}

code() { # imprime solo el código HTTP de la última petición curl guardada en $BODY
  echo "$BODY"
}

if [ "$SCENARIO" = "all" ] || [ "$SCENARIO" = "normal" ]; then
  echo "== Escenario 1 · Flujo normal =="
  TOKEN=$(token "$USER" "$PASSWORD")
  echo "login:            $(curl -s -o /dev/null -w '%{http_code}' -X POST "$AUTH_URL/auth/login" -H 'Content-Type: application/json' -d "{\"username\":\"$USER\",\"password\":\"$PASSWORD\"}") (200)"
  echo "verify:           $(curl -s -o /dev/null -w '%{http_code}' "$AUTH_URL/auth/verify" -H "Authorization: Bearer $TOKEN") (200)"
  echo "GET /api/pagos:   $(curl -s -o /dev/null -w '%{http_code}' "$API_URL/api/pagos" -H "Authorization: Bearer $TOKEN") (200)"
  echo "POST /api/pagos:  $(curl -s -o /dev/null -w '%{http_code}' -X POST "$API_URL/api/pagos" -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{"concepto":"Pago de prueba","monto":10.50}') (201)"
  echo "sin token:        $(curl -s -o /dev/null -w '%{http_code}' "$API_URL/api/pagos") (401)"
  echo "token alterado:   $(curl -s -o /dev/null -w '%{http_code}' "$API_URL/api/pagos" -H "Authorization: Bearer $(alter "$TOKEN")") (401)"
  echo "admin con cliente:$(curl -s -o /dev/null -w '%{http_code}' "$API_URL/api/admin" -H "Authorization: Bearer $TOKEN") (403)"
fi

if [ "$SCENARIO" = "all" ] || [ "$SCENARIO" = "security" ]; then
  echo "== Escenario 2 · Fuerza bruta (15 x 401) -> Alerta 2 =="
  for i in $(seq 1 15); do
    curl -s -o /dev/null -X POST "$AUTH_URL/auth/login" -H 'Content-Type: application/json' \
      -d "{\"username\":\"$USER\",\"password\":\"clave_erronea_$i\"}"
  done
  echo "15 logins fallidos enviados (revisa /metrics: auth_login_attempts_total{result=\"failure\"})"
fi

if [ "$SCENARIO" = "all" ] || [ "$SCENARIO" = "operational" ]; then
  echo "== Escenario 3 · Errores 500 (8 x 500) -> Alerta 1 =="
  TOKEN=$(token "$USER" "$PASSWORD")
  for i in $(seq 1 8); do
    curl -s -o /dev/null "$API_URL/api/error" -H "Authorization: Bearer $TOKEN"
  done
  echo "8 llamadas a /api/error enviadas. Al cesar, la alerta se resolverá (RESOLVED) en 1-2 min."
fi

echo "Métricas actuales (401/403/500):"
echo "--- auth-service ---"; curl -s "$AUTH_URL/metrics" | grep -E 'http_requests_total.*status="(401|403|500)"' || true
echo "--- api-service ---";  curl -s "$API_URL/metrics"  | grep -E 'http_requests_total.*status="(401|403|500)"' || true
