"""Límite de intentos al entrar: tres fallos y tres horas de espera, o un captcha para seguir antes.

El límite va por usuario, no por equipo, para frenar también a quien prueba desde muchos sitios. Como
cualquiera podría bloquear así a otra persona, el captcha permite siempre continuar.
"""

import base64
import json
import secrets
from datetime import timedelta

from altcha import create_challenge, verify_solution
from django.conf import settings
from django.utils import timezone
from django.utils.crypto import salted_hmac

from ..models import IntentosAcceso

MAX_FALLOS = 3
ESPERA = timedelta(hours=3)
CADUCA = timedelta(minutes=20)
COSTE = 5_000  # Con estos valores un móvil corriente tarda unos segundos.
VUELTAS = 1_000


def _secreto(uso):
    return salted_hmac(f"captcha-{uso}", settings.SECRET_KEY, algorithm="sha256").hexdigest()


def abrir(usuario):
    """Fila bloqueada hasta que termine la transacción: los intentos simultáneos esperan su turno."""
    clave = salted_hmac("intentos-acceso", usuario.strip().lower(), algorithm="sha256").hexdigest()
    IntentosAcceso.objects.get_or_create(clave=clave)
    intentos = IntentosAcceso.objects.select_for_update().get(clave=clave)
    if intentos.fallos and intentos.ultimo + ESPERA <= timezone.now():
        intentos.fallos = 0
    return intentos


def bloqueado(intentos):
    return intentos.fallos >= MAX_FALLOS


def disponible_a_las(intentos):
    return timezone.localtime(intentos.ultimo + ESPERA)


def anotar_fallo(intentos):
    intentos.fallos += 1
    intentos.ultimo = timezone.now()
    intentos.save()


def crear_captcha(intentos):
    """Reto para el navegador. Va atado al número de fallos: tras otro fallo, la solución ya no vale."""
    reto = create_challenge(
        "PBKDF2/SHA-256", COSTE, counter=VUELTAS + secrets.randbelow(VUELTAS), expires_at=timezone.now() + CADUCA,
        data={"clave": intentos.clave, "fallos": intentos.fallos},
        hmac_secret=_secreto("reto"), hmac_key_secret=_secreto("clave"),
    )
    return json.dumps(reto.to_dict())


def captcha_resuelto(intentos, respuesta):
    if not respuesta or len(respuesta) > 5_000:
        return False
    if not verify_solution(respuesta, _secreto("reto"), hmac_key_secret=_secreto("clave")).verified:
        return False
    datos = json.loads(base64.b64decode(respuesta))["challenge"]["parameters"].get("data") or {}
    return datos == {"clave": intentos.clave, "fallos": intentos.fallos}


def limpiar():
    IntentosAcceso.objects.filter(ultimo__lt=timezone.now() - ESPERA).delete()
