"""Textos que se guardan en la base de datos y se enseñan después en el idioma de quien los lee.

El español es el idioma de origen: los demás se traducen en crm/locale/. Para añadir uno basta con
ponerlo en LANGUAGES (config/settings.py) y traducir su archivo django.po.
"""

from functools import wraps

from django.utils.translation import gettext, override

ORIGEN = "es"


def en_espanol(funcion):
    """Para lo que no depende de quien mira: lo que se envía a la IA y lo que comparte todo el despacho."""

    @wraps(funcion)
    def envuelta(*args, **kwargs):
        with override(ORIGEN):
            return funcion(*args, **kwargs)

    return envuelta


original = en_espanol(str)


def guardable(texto, **datos):
    """Texto sin traducir y sus datos, listo para un JSONField. Un dato puede ser también `guardable` o una lista."""
    return {"texto": original(texto), "datos": datos}


def mostrar(valor):
    """Lo contrario de `guardable`. Una cadena suelta se deja igual: es un dato, no un texto de la aplicación."""
    if isinstance(valor, dict):
        return gettext(valor["texto"]) % {clave: mostrar(dato) for clave, dato in valor["datos"].items()}
    if isinstance(valor, list):
        return ", ".join(map(mostrar, valor))
    return "" if valor is None else str(valor)
