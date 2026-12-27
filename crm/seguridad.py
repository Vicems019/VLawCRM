"""Defensas que valen para toda la aplicación: cabeceras del navegador y errores que no cuentan nada."""

import logging
import secrets
import sys

from django.conf import settings
from django.http import HttpResponseServerError
from django.template.loader import render_to_string

registro = logging.getLogger("crm.seguridad")


class CabecerasMiddleware:
    """Django añade el resto de cabeceras (ver el final de config/settings.py)."""

    def __init__(self, siguiente):
        self.siguiente = siguiente

    def __call__(self, request):
        respuesta = self.siguiente(request)
        respuesta.setdefault("Permissions-Policy", "camera=(), geolocation=(), microphone=(), payment=(), usb=()")
        if settings.SESSION_COOKIE_NAME in request.COOKIES:
            # En un equipo compartido, «Atrás» no debe enseñar las fichas después de salir.
            respuesta.setdefault("Cache-Control", "private, no-store")
        return respuesta


def anotar_fallo(que):
    """Deja el detalle del error en el registro del servidor y devuelve un código para enseñar en pantalla."""
    codigo = secrets.token_hex(3).upper()
    registro.error("Referencia %s: %s", codigo, que, exc_info=sys.exc_info()[0] is not None)
    return codigo


def error_500(request):
    codigo = anotar_fallo(f"error sin controlar en {request.method} {request.path}")
    return HttpResponseServerError(render_to_string("500.html", {"codigo": codigo}))
