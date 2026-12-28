from django import template
from django.utils.formats import date_format
from django.utils.http import urlencode
from django.utils.translation import get_language, gettext

from crm.services import idiomas
from crm.views.comun import FILAS

register = template.Library()
register.filter("mostrar", idiomas.mostrar)


@register.inclusion_tag("crm/piezas/campo.html")
def campo(campo, ancho=""):
    return {"campo": campo, "ancho": ancho, "es_casilla": campo.field.widget.__class__.__name__ == "CheckboxInput"}


@register.inclusion_tag("crm/piezas/icono.html")
def icono(cual):
    """Dibujo de «editar», «borrar» o «buscar». El nombre de la acción va en el botón, con aria-label y title."""
    return {"cual": cual}


@register.filter
def tamano(bytes_):
    """1536 → «2 KB», 2097152 → «2,0 MB»."""
    if bytes_ < 1024 * 1024:
        return f"{max(1, round(bytes_ / 1024))} KB"
    megas = f"{bytes_ / 1024 / 1024:.1f} MB"
    return megas.replace(".", ",") if get_language() == "es" else megas


@register.filter
def dia_corto(fecha, formato):
    """«28 dic» en español, donde los meses van en minúscula, y «28 Dec» en inglés."""
    texto = date_format(fecha, formato)
    return texto.lower() if get_language() == "es" else texto


@register.filter
def traducir_lista(texto):
    """Lista de nombres guardada en español y separada por comas."""
    return ", ".join(gettext(nombre) for nombre in texto.split(", "))


@register.simple_tag(takes_context=True)
def con_pagina(context, numero):
    """Conserva los filtros al cambiar de página."""
    parametros = context["request"].GET.dict()
    parametros["pagina"] = numero
    return "?" + urlencode(parametros)


@register.inclusion_tag("crm/piezas/filas.html")
def elegir_filas(pagina):
    """Desplegable para elegir cuántas filas enseña una lista."""
    return {"opciones": FILAS, "actuales": pagina.paginator.per_page}
