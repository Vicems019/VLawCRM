"""Calendario de la portada: cuatro semanas con los plazos de cada día y los días que no cuentan."""

from datetime import timedelta

from .plazos import motivo_inhabil

SEMANAS = 4
DIAS = SEMANAS * 7
HUECOS = 3  # Líneas por día. Si hay más plazos, la última dice cuántos faltan y la altura no cambia.
UN_DIA = timedelta(days=1)


def lunes_de(dia):
    return dia - timedelta(days=dia.weekday())


def construir(hoy, plazos, por_confirmar, festivos, *, inicio=None, elegido=None):
    """Prepara la cuadrícula. `plazos`: pendientes; `por_confirmar`: documentos con plazos propuestos."""
    if inicio is None:
        se_ve = elegido is None or 0 <= (elegido - lunes_de(hoy)).days < DIAS
        inicio = hoy if se_ve else elegido
    inicio = lunes_de(inicio)
    fin = inicio + timedelta(days=DIAS - 1)
    por_dia = {}
    for documento in por_confirmar:  # Aún no tienen fecha: se muestran hoy, los primeros.
        if documento.expediente:
            por_dia.setdefault(hoy, []).append({
                "titulo": "Plazo por confirmar", "clase": "duda", "expediente": documento.expediente,
                "documento": documento,
            })
    atrasados = 0
    for plazo in plazos:
        if plazo.vence < min(inicio, hoy):
            atrasados += 1
        por_dia.setdefault(plazo.vence, []).append({
            "titulo": plazo.titulo, "clase": plazo.urgencia, "hora": plazo.hora, "expediente": plazo.expediente,
        })

    dias = []
    for n in range(DIAS):
        dia = inicio + timedelta(days=n)
        marcas = por_dia.get(dia, [])
        visibles = marcas if len(marcas) <= HUECOS else marcas[:HUECOS - 1]
        dias.append({
            "fecha": dia, "inhabil": bool(motivo_inhabil(dia, festivos=festivos)), "hoy": dia == hoy,
            "elegido": dia == elegido, "con_mes": n == 0 or dia.day == 1,
            "marcas": visibles, "total": len(marcas), "ocultas": len(marcas) - len(visibles),
        })
    return {
        "semanas": [dias[n:n + 7] for n in range(0, DIAS, 7)], "inicio": inicio, "fin": fin,
        "anterior": inicio - timedelta(days=DIAS), "siguiente": inicio + timedelta(days=DIAS),
        "es_actual": inicio == lunes_de(hoy), "atrasados": atrasados,
    }


def aviso(hoy, festivos):
    """Avisa cuando se acerca o dura una pausa larga del calendario judicial. Si no, devuelve None."""
    siguiente = hoy + UN_DIA
    while motivo_inhabil(siguiente, festivos=festivos):
        siguiente += UN_DIA
    if (siguiente - hoy).days <= 4:
        return None
    return {"hoy_cuenta": not motivo_inhabil(hoy, festivos=festivos), "vuelta": siguiente}
