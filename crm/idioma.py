"""Idioma de cada petición: el que la persona eligió en Ajustes y, antes de entrar, el último usado en ese navegador."""

from django.conf import settings
from django.utils import translation

UN_ANO = 365 * 24 * 3600


class IdiomaMiddleware:
    """No se mira el idioma del navegador: la aplicación sale en español mientras nadie elija otro."""

    def __init__(self, siguiente):
        self.siguiente = siguiente

    def __call__(self, request):
        recordado = request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME)
        if recordado not in dict(settings.LANGUAGES):
            recordado = settings.LANGUAGE_CODE
        with translation.override(request.user.idioma if request.user.is_authenticated else recordado):
            respuesta = self.siguiente(request)
        if request.user.is_authenticated and request.user.idioma != recordado:
            respuesta.set_cookie(
                settings.LANGUAGE_COOKIE_NAME, request.user.idioma, max_age=UN_ANO, httponly=True, samesite="Lax",
                secure=settings.SESSION_COOKIE_SECURE,
            )
        return respuesta
