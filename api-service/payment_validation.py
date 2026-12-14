"""Validación del pago antes de incorporarlo al registro en memoria."""
import math
from decimal import Decimal, InvalidOperation


def parse_payment(body):
    if not isinstance(body, dict):
        raise ValueError("datos_invalidos")
    concept = body.get("concepto")
    if not isinstance(concept, str) or not concept.strip():
        raise ValueError("datos_invalidos")
    try:
        amount = Decimal(str(body.get("monto")))
    except InvalidOperation as exc:
        raise ValueError("monto_invalido") from exc
    if not amount.is_finite():
        raise ValueError("monto_invalido")
    if amount <= 0:
        raise ValueError("datos_invalidos")
    # La API serializa el monto como float. Evitar infinito y redondeo a cero.
    value = float(amount)
    if not math.isfinite(value) or value == 0:
        raise ValueError("monto_invalido")
    return concept.strip(), value
