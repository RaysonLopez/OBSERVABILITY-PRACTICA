# Informe técnico — actualización de seguridad y validación

## Cambios incorporados

### Seguridad de la llave RSA

La llave privada RSA queda montada únicamente en `auth-service`. El servicio de identidad conserva el volumen de trabajo y `api-service` deja de recibir la llave privada. La API valida los tokens mediante el JWKS público del servicio de identidad.

Commit: `fix(compose): restringir la llave privada RSA al servicio de identidad`.

### Validación de pagos

La API valida antes de registrar un pago:

- formato y presencia de `amount`;
- monto estrictamente positivo;
- precisión máxima de dos decimales;
- moneda permitida (`USD`);
- formato de `description` cuando se proporciona.

La lógica está separada en `api-service/payment_validation.py` y cuenta con pruebas unitarias. El `Dockerfile` incluye el nuevo módulo en la imagen.

Commit: `fix(api): validar el formato y los montos de pagos antes de registrarlos`.

## Verificación

Ejecutado localmente:

```bash
python -m unittest discover -s api-service
```

Resultado: **3 pruebas ejecutadas, 3 correctas (`OK`)**.

## Reproducción

```bash
docker compose --profile observability up -d --build
python -m unittest discover -s api-service
```

No se incluyen secretos, tokens, archivos `.env` ni llaves privadas en el repositorio.
