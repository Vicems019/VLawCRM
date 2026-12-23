"""Calendario de la portada: una línea por asunto y los días que no cuentan para los plazos."""

from datetime import timedelta

from .plazos import motivo_inhabil

DIAS = 42
ANCHO_ETIQUETA = 9  # Columnas que ocupa el rótulo de un plazo junto a su marca.
PRIMERA_COLUMNA = 2  # La columna 1 es el nombre del asunto.
PRIMERA_FILA = 3  # Las filas 1 y 2 son el mes y el día.
MAX_ASUNTOS = 12
UN_DIA = timedelta(days=1)


def _colocar(marcas):
    """Reparte los rótulos en niveles para que no se tapen. Devuelve cuántos niveles hacen falta."""
    libres = []  # Por cada nivel, la primera columna libre.
    for marca in marcas:
        columna = marca["columna"]
        ultima = PRIMERA_COLUMNA + DIAS - 1
        marca["a_la_izquierda"] = columna + ANCHO_ETIQUETA - 1 > ultima
        marca["desde"] = columna - ANCHO_ETIQUETA + 1 if marca["a_la_izquierda"] else columna
        nivel = next((n for n, libre in enumerate(libres) if libre <= marca["desde"]), len(libres))
        if nivel == len(libres):
            libres.append(0)
        libres[nivel] = marca["desde"] + ANCHO_ETIQUETA
        marca["nivel"] = nivel
    return max(1, len(libres))


def construir(hoy, plazos, por_confirmar, festivos):
    """Prepara la cuadrícula. `plazos`: pendientes; `por_confirmar`: documentos con plazos propuestos."""
    inicio = hoy - timedelta(days=hoy.weekday())
    fin = inicio + timedelta(days=DIAS - 1)
    dias = []
    for n in range(DIAS):
        dia = inicio + timedelta(days=n)
        dias.append({
            "fecha": dia, "letra": "LMXJVSD"[dia.weekday()], "columna": PRIMERA_COLUMNA + n,
            "inhabil": bool(motivo_inhabil(dia, festivos=festivos)), "hoy": dia == hoy,
        })
    meses = []
    for dia in dias:
        if not meses or meses[-1]["fecha"].month != dia["fecha"].month:
            meses.append({"fecha": dia["fecha"], "desde": dia["columna"]})
        meses[-1]["hasta"] = dia["columna"] + 1

    asuntos = {}

    def marcar(expediente, fecha, **marca):
        asunto = asuntos.setdefault(expediente.pk, {"expediente": expediente, "marcas": []})
        columna = PRIMERA_COLUMNA + max(0, (fecha - inicio).days)  # Lo muy vencido, en el primer día.
        asunto["marcas"].append({"columna": columna, "fecha": fecha, **marca})

    for plazo in plazos:
        if plazo.vence <= fin:
            marcar(plazo.expediente, plazo.vence, titulo=plazo.titulo, clase=plazo.urgencia)
    for documento in por_confirmar:
        if documento.expediente:
            marcar(documento.expediente, hoy, titulo="Plazo por confirmar", clase="duda", documento=documento)

    todos = sorted(asuntos.values(), key=lambda a: min(m["fecha"] for m in a["marcas"]))
    fila = PRIMERA_FILA
    for asunto in todos[:MAX_ASUNTOS]:
        asunto["marcas"].sort(key=lambda m: m["columna"])
        niveles = _colocar(asunto["marcas"])
        for marca in asunto["marcas"]:
            marca["fila"] = fila + marca["nivel"]
        asunto["desde"], asunto["hasta"] = fila, fila + niveles
        fila += niveles
    return {
        "dias": dias, "meses": meses, "asuntos": todos[:MAX_ASUNTOS], "ultima_fila": fila,
        "ocultos": max(0, len(todos) - MAX_ASUNTOS),
    }


def aviso(hoy, festivos):
    """Avisa cuando se acerca o dura una pausa larga del calendario judicial. Si no, devuelve None."""
    siguiente = hoy + UN_DIA
    while motivo_inhabil(siguiente, festivos=festivos):
        siguiente += UN_DIA
    if (siguiente - hoy).days <= 4:
        return None
    return {"hoy_cuenta": not motivo_inhabil(hoy, festivos=festivos), "vuelta": siguiente}
