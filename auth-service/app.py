"""Servicio de Identidad (fintech-auth).

Emite JWT firmados con RS256 (clave privada RSA local, nunca se expone),
publica la clave pública en formato JWKS para que otros servicios validen
la firma sin compartir secretos, y expone métricas Prometheus en /metrics.

Endpoints:
  POST /auth/login                  -> {access_token, ...} | 400 | 401
  GET  /auth/verify                 -> claims del token | 401
  GET  /.well-known/jwks.json       -> llaves públicas (JWKS)
  GET  /health                      -> estado del servicio
  GET  /metrics                     -> métricas Prometheus
"""

import base64
import hmac
import os
import time
import uuid
from pathlib import Path

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from flask import Flask, g, jsonify, request
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

SERVICE_NAME = os.getenv("SERVICE_NAME", "auth-service")
ISSUER = os.getenv("JWT_ISSUER", "fintech-auth")
AUDIENCE = os.getenv("JWT_AUDIENCE", "fintech-api")
KID = os.getenv("JWT_KID", "fintech-auth-key-1")
TOKEN_TTL_MINUTES = int(os.getenv("TOKEN_TTL_MINUTES", "60"))
KEY_PATH = Path(os.getenv("JWT_PRIVATE_KEY_PATH", "keys/private.pem"))

app = Flask(__name__)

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
LOGIN_ATTEMPTS = Counter(
    "auth_login_attempts_total",
    "Intentos de inicio de sesión por resultado",
    ["service", "result"],
)


@app.before_request
def _start_timer():
    g.start_time = time.time()


@app.after_request
def _record_metrics(response):
    # /health y /metrics quedarían fuera: son cortinas de monitoreo, no negocio,
    # y contarlas contaminaría las tasas de error de los paneles de Grafana.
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
# Llave RSA (RS256): se genera UNA vez y se persiste en el volumen ./keys.
# Solo la clave privada vive aquí; la pública se publica vía JWKS.
# ---------------------------------------------------------------------------
def _load_or_create_private_key(path: Path):
    if path.exists():
        return path.read_bytes()
    path.parent.mkdir(parents=True, exist_ok=True)
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    path.write_bytes(pem)
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    path.with_name("public.pem").write_bytes(public_pem)
    app.logger.warning("Par de llaves RS256 generado en %s (persístelo, no lo subas a Git)", path)
    return pem


PRIVATE_KEY_PEM = _load_or_create_private_key(KEY_PATH)
# cryptography -> objeto público para derivar n/e del JWKS
_PUBLIC_KEY = serialization.load_pem_private_key(PRIVATE_KEY_PEM, password=None).public_key()


def _b64url_uint(value: int) -> str:
    raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _jwks():
    numbers = _PUBLIC_KEY.public_numbers()
    return {
        "keys": [
            {
                "kty": "RSA",
                "use": "sig",
                "kid": KID,
                "alg": "RS256",
                "n": _b64url_uint(numbers.n),
                "e": _b64url_uint(numbers.e),
            }
        ]
    }


# ---------------------------------------------------------------------------
# Usuarios demo (en producción: base de datos con hashes bcrypt/argon2 y
# contraseñas desde el gestor de secretos; aquí solo con fines académicos).
# Las contraseñas se leen de variables de entorno, con valores por defecto
# únicamente para desarrollo local.
# ---------------------------------------------------------------------------
USERS = {
    "admin": {
        "id": 1,
        "password": os.getenv("ADMIN_PASSWORD", "admin123"),
        "role": "admin",
    },
    "cliente": {
        "id": 2,
        "password": os.getenv("CLIENTE_PASSWORD", "cliente123"),
        "role": "cliente",
    },
}


def _issue_token(username: str, user: dict) -> str:
    now = int(time.time())
    payload = {
        "sub": str(user["id"]),
        "username": username,
        "role": user["role"],
        "iss": ISSUER,
        "aud": AUDIENCE,
        "iat": now,
        "exp": now + TOKEN_TTL_MINUTES * 60,
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(
        payload, PRIVATE_KEY_PEM, algorithm="RS256", headers={"kid": KID}
    )


def _decode_bearer(token: str):
    return jwt.decode(
        token,
        _PUBLIC_KEY,
        algorithms=["RS256"],
        issuer=ISSUER,
        audience=AUDIENCE,
    )


@app.route("/health", methods=["GET"])
def health():
    return jsonify(status="ok", service=SERVICE_NAME, issuer=ISSUER, kid=KID)


@app.route("/.well-known/jwks.json", methods=["GET"])
def jwks():
    return jsonify(_jwks())


@app.route("/auth/login", methods=["POST"])
def login():
    body = request.get_json(silent=True) or {}
    username = body.get("username")
    password = body.get("password")
    if not username or not password:
        LOGIN_ATTEMPTS.labels(service=SERVICE_NAME, result="failure").inc()
        return jsonify(error="faltan_credenciales", detail="username y password son obligatorios"), 400

    user = USERS.get(username)
    # compare_digest evita filtrar por tiempo si el usuario existe o no.
    password_ok = user is not None and hmac.compare_digest(password, user["password"])
    if not password_ok:
        LOGIN_ATTEMPTS.labels(service=SERVICE_NAME, result="failure").inc()
        app.logger.warning("Login fallido para usuario=%s desde %s", username, request.remote_addr)
        return jsonify(error="credenciales_invalidas"), 401

    LOGIN_ATTEMPTS.labels(service=SERVICE_NAME, result="success").inc()
    token = _issue_token(username, user)
    return jsonify(
        access_token=token,
        token_type="Bearer",
        expires_in=TOKEN_TTL_MINUTES * 60,
        user={"username": username, "role": user["role"]},
    )


@app.route("/auth/verify", methods=["GET"])
def verify():
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return jsonify(error="token_ausente", detail="Falta el encabezado Authorization: Bearer <token>"), 401
    token = auth_header.removeprefix("Bearer ").strip()
    try:
        claims = _decode_bearer(token)
    except jwt.PyJWTError as exc:
        return jsonify(error="token_invalido_o_expirado", detail=str(exc)), 401
    return jsonify(valid=True, claims=claims)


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
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "8001")))
