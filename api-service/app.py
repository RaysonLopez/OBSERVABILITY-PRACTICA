"""API de Transacciones (fintech-api), protegida por JWT RS256.

No conoce ninguna clave privada ni comparte secretos con el servicio de
identidad: valida la firma contra el JWKS público que publica
auth-service (/.well-known/jwks.json), igual que Amazon API Gateway haría
con el JWKS de un User Pool de Amazon Cognito.

Endpoints (todos exigen Authorization: Bearer <token>, excepto /health):
  GET  /api/pagos          -> lista de pagos (cualquier rol)
  POST /api/pagos          -> crea un pago (201)
  GET  /api/pagos/<id>     -> detalle de un pago
  GET  /api/perfil         -> claims del token actual
  GET  /api/admin          -> solo rol admin (403 para cliente)
  GET  /api/error          -> FALLA A PROPÓSITO con 500 (simulación de incidente)
  GET  /health, /metrics   -> sin autenticación (monitoreo)
"""

import os
import time
from functools import wraps
from decimal import Decimal, InvalidOperation

import jwt
from flask import Flask, g, jsonify, request
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

SERVICE_NAME = os.getenv("SERVICE_NAME", "api-service")
ISSUER = os.getenv("JWT_ISSUER", "fintech-auth")
AUDIENCE = os.getenv("JWT_AUDIENCE", "fintech-api")
JWKS_URL = os.getenv(
    "AUTH_JWKS_URL", "http://auth-service:8001/.well-known/jwks.json"
)

app = Flask(__name__)

# Cliente JWKS de PyJWT: descarga las llaves públicas, las cachea y las rota.
_jwks_client = jwt.PyJWKClient(JWKS_URL, cache_jwk_set=True, lifespan=3600)

# ---------------------------------------------------------------------------
# Métricas Prometheus
# ---------------------------------------------------------------------------
HTTP_REQUESTS = Counter(
    "http_requests_total",
    "Total de peticiones HTTP por servicio, endpoint y código de estado",
    ["service", "endpoint", "method", "status"],
)
HTTP_DURATION = Histogram(
    "http_request_duration_seconds",
    "Duración de las peticiones HTTP en segundos",
    ["service", "endpoint", "method"],
)


@app.before_request
def _start_timer():
    g.start_time = time.time()


@app.after_request
def _record_metrics(response):
    if request.path in ("/health", "/metrics"):
        return response
    endpoint = request.endpoint or request.path
    HTTP_REQUESTS.labels(
        service=SERVICE_NAME,
        endpoint=endpoint,
        method=request.method,
        status=str(response.status_code),
    ).inc()
    if hasattr(g, "start_time"):
        HTTP_DURATION.labels(
            service=SERVICE_NAME, endpoint=endpoint, method=request.method
        ).observe(time.time() - g.start_time)
    return response


# ---------------------------------------------------------------------------
# Autenticación / autorización
# ---------------------------------------------------------------------------
def require_auth(roles=None):
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            auth_header = request.headers.get("Authorization", "")
            if not auth_header.startswith("Bearer "):
                return jsonify(
                    error="token_ausente",
                    detail="Falta el encabezado Authorization: Bearer <token>",
                ), 401
            token = auth_header.removeprefix("Bearer ").strip()
            try:
                signing_key = _jwks_client.get_signing_key_from_jwt(token)
            except Exception as exc:  # JWKS inalcanzable: identidad degradada
                app.logger.error("No se pudo obtener el JWKS (%s): %s", JWKS_URL, exc)
                return jsonify(
                    error="auth_service_no_disponible",
                    detail="No se pudo contactar al servicio de identidad (JWKS)",
                ), 503
            try:
                claims = jwt.decode(
                    token,
                    signing_key.key,
                    algorithms=["RS256"],
                    issuer=ISSUER,
                    audience=AUDIENCE,
                )
            except jwt.ExpiredSignatureError:
                return jsonify(error="token_expirado"), 401
            except jwt.PyJWTError as exc:
                return jsonify(error="token_invalido", detail=str(exc)), 401

            if roles and claims.get("role") not in roles:
                return jsonify(
                    error="prohibido",
                    detail=f"El rol '{claims.get('role')}' no tiene acceso a este recurso",
                    required_roles=roles,
                ), 403
            g.claims = claims
            return view(*args, **kwargs)

        return wrapper

    return decorator


# ---------------------------------------------------------------------------
# Datos demo en memoria (en producción: base de datos transaccional)
# ---------------------------------------------------------------------------
PAYMENTS = [
    {"id": 1, "concepto": "Pago de servicios básicos", "monto": 45.50, "moneda": "USD", "estado": "completado", "owner": "cliente"},
    {"id": 2, "concepto": "Transferencia interna", "monto": 120.00, "moneda": "USD", "estado": "completado", "owner": "cliente"},
]
_next_id = 3


@app.route("/health", methods=["GET"])
def health():
    return jsonify(status="ok", service=SERVICE_NAME, jwks_url=JWKS_URL)


@app.route("/api/pagos", methods=["GET"])
@require_auth()
def list_payments():
    return jsonify(pagos=PAYMENTS, total=len(PAYMENTS))


@app.route("/api/pagos", methods=["POST"])
@require_auth()
def create_payment():
    global _next_id
    body = request.get_json(silent=True) or {}
    concepto = (body.get("concepto") or "").strip()
    try:
        monto = Decimal(str(body.get("monto")))
    except (InvalidOperation, TypeError):
        return jsonify(error="monto_invalido"), 400
    if not concepto or monto <= 0:
        return jsonify(
            error="datos_invalidos",
            detail="'concepto' no puede estar vacío y 'monto' debe ser > 0",
        ), 400
    payment = {
        "id": _next_id,
        "concepto": concepto,
        "monto": float(monto),
        "moneda": body.get("moneda", "USD"),
        "estado": "pendiente",
        "owner": g.claims.get("username"),
    }
    _next_id += 1
    PAYMENTS.append(payment)
    return jsonify(pago=payment), 201


@app.route("/api/pagos/<int:payment_id>", methods=["GET"])
@require_auth()
def get_payment(payment_id):
    for payment in PAYMENTS:
        if payment["id"] == payment_id:
            return jsonify(pago=payment)
    return jsonify(error="pago_no_encontrado"), 404


@app.route("/api/perfil", methods=["GET"])
@require_auth()
def profile():
    return jsonify(claims=g.claims)


@app.route("/api/admin", methods=["GET"])
@require_auth(roles=["admin"])
def admin_only():
    return jsonify(message="Acceso de administrador concedido", claims=g.claims)


@app.route("/api/error", methods=["GET"])
@require_auth()
def simulated_error():
    """Fallo 500 determinista para disparar la Alerta 1 (incidente operativo)."""
    app.logger.error("Fallo interno simulado invocado por %s", g.claims.get("username"))
    return jsonify(
        error="error_interno_simulado",
        detail="Se provocó un HTTP 500 a propósito para probar la alerta de disponibilidad",
    ), 500


@app.route("/metrics", methods=["GET"])
def metrics():
    return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}


@app.errorhandler(404)
def not_found(_):
    return jsonify(error="no_encontrado"), 404


@app.errorhandler(405)
def method_not_allowed(_):
    return jsonify(error="metodo_no_permitido"), 405


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "8002")))
