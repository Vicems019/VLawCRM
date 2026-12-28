"""Calendario de la portada: cuatro semanas con los plazos de cada día y los días que no cuentan."""

from datetime import timedelta

from django.utils.translation import gettext as _

from .plazos import motivo_inhabil

SEMANAS = 4
DIAS = SEMANAS * 7
VISIBLES = 2  # Plazos que se enseñan por día. El resto se resume en una barra y la altura no cambia.
UN_DIA = timedelta(days=1)


def lunes_de(dia):
    return dia - timedelta(days=dia.weekday())


def construir(hoy, pendientes, por_confirmar, festivos, *, inicio=None, elegido=None):
    """Prepara la cuadrícula. De `pendientes` solo se leen los plazos de las semanas que se ven."""
    if inicio is None:
        se_ve = elegido is None or 0 <= (elegido - lunes_de(hoy)).days < DIAS
        inicio = hoy if se_ve else elegido
    inicio = lunes_de(inicio)
    fin = inicio + timedelta(days=DIAS - 1)
    por_dia = {}
    for documento in por_confirmar:  # Aún no tienen fecha: se muestran hoy, los primeros.
        if documento.expediente:
            por_dia.setdefault(hoy, []).append({
                "titulo": _("Plazo por confirmar"), "clase": "duda", "expediente": documento.expediente,
                "documento": documento,
            })
    for plazo in pendientes.filter(vence__range=(inicio, fin)):
        por_dia.setdefault(plazo.vence, []).append({
            "titulo": plazo.titulo, "clase": plazo.urgencia, "hora": plazo.hora, "expediente": plazo.expediente,
        })

    dias = []
    for n in range(DIAS):
        dia = inicio + timedelta(days=n)
        marcas = por_dia.get(dia, [])
        dias.append({
            "fecha": dia, "inhabil": bool(motivo_inhabil(dia, festivos=festivos)), "hoy": dia == hoy,
            "elegido": dia == elegido, "con_mes": n == 0 or dia.day == 1,
            "marcas": marcas[:VISIBLES], "total": len(marcas), "ocultas": max(len(marcas) - VISIBLES, 0),
        })
    return {
        "semanas": [dias[n:n + 7] for n in range(0, DIAS, 7)], "inicio": inicio, "fin": fin,
        "anterior": inicio - timedelta(days=DIAS), "siguiente": inicio + timedelta(days=DIAS),
        "es_actual": inicio == lunes_de(hoy), "atrasados": pendientes.filter(vence__lt=min(inicio, hoy)).count(),
    }


def aviso(hoy, festivos):
    """Avisa cuando se acerca o dura una pausa larga del calendario judicial. Si no, devuelve None."""
    siguiente = hoy + UN_DIA
    while motivo_inhabil(siguiente, festivos=festivos):
        siguiente += UN_DIA
    if (siguiente - hoy).days <= 4:
        return None
    return {"hoy_cuenta": not motivo_inhabil(hoy, festivos=festivos), "vuelta": siguiente}
