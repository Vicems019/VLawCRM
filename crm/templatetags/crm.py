from django import template
from django.utils.http import urlencode

from crm.views.comun import FILAS

register = template.Library()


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
    return f"{bytes_ / 1024 / 1024:.1f} MB".replace(".", ",")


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
