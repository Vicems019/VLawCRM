"""Cómputo de plazos con el calendario procesal español.

Son reglas fijas y comprobadas con pruebas: la IA nunca calcula una fecha.

Reglas aplicadas:
- El cómputo empieza el día siguiente a la notificación (LEC 133.1, LPAC 30.3).
- Días hábiles judiciales: no cuentan sábados, domingos, festivos, agosto ni del 24 de
  diciembre al 6 de enero (LEC 130.2, LOPJ 182 y 183), salvo actuaciones urgentes.
- Vía administrativa: no cuentan sábados, domingos ni festivos; agosto sí (LPAC 30.2).
- Los plazos por meses van de fecha a fecha y, si acaban en día inhábil, pasan al
  siguiente hábil (LEC 133.3 y 133.4, LPAC 30.4 y 30.5).
- Día de gracia: en vía judicial, hasta las 15:00 del día hábil siguiente (LEC 135.5).

Los festivos autonómicos y locales solo cuentan si el despacho los añade en Ajustes.
"""

import calendar
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta

from django.utils.translation import gettext_noop

from .idiomas import guardable

HABILES, NATURALES, MESES = "habiles", "naturales", "meses"
MAX_CANTIDAD = {HABILES: 365, NATURALES: 730, MESES: 60}
FESTIVOS_NACIONALES = {
    (1, 1): "Año Nuevo",
    (1, 6): "Epifanía",
    (5, 1): "Día del Trabajo",
    (8, 15): "Asunción",
    (10, 12): "Fiesta Nacional",
    (11, 1): "Todos los Santos",
    (12, 6): "Día de la Constitución",
    (12, 8): "Inmaculada Concepción",
    (12, 25): "Navidad",
}


def domingo_de_pascua(anio):
    """Algoritmo gregoriano anónimo (Meeus/Jones/Butcher)."""
    a, b, c = anio % 19, anio // 100, anio % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    mes, dia = divmod(h + m - 7 * n + 114, 31)
    return date(anio, mes, dia + 1)


@dataclass
class Resultado:
    vence: date
    gracia: date | None
    empieza: date
    saltados: list = field(default_factory=list)  # [(motivo, días)]
    prorrogado: bool = False

    def explicacion(self):
        """Líneas `guardable`: se conservan con el plazo y cada persona las lee en su idioma."""
        lineas = [guardable(
            gettext_noop("El cómputo empieza el %(dia)s, el día siguiente a la notificación."), dia=f"{self.empieza:%d/%m/%Y}"
        )]
        if self.saltados:
            detalle = [guardable("%(motivo)s (%(dias)s)", motivo=guardable(m), dias=dias) for m, dias in self.saltados]
            lineas.append(guardable(gettext_noop("Días que no cuentan: %(detalle)s."), detalle=detalle))
        if self.prorrogado:
            lineas.append(guardable(gettext_noop("El último día era inhábil, así que pasa al siguiente día hábil.")))
        if self.gracia:
            lineas.append(guardable(gettext_noop("Día de gracia: hasta las 15:00 del %(dia)s."), dia=f"{self.gracia:%d/%m/%Y}"))
        return lineas


def motivo_inhabil(dia, *, administrativo=False, urgente=False, festivos=None):
    """Por qué un día no cuenta, o None si es hábil."""
    festivos = festivos or {}
    if dia.weekday() >= 5:
        return gettext_noop("sábados y domingos")
    if not administrativo and not urgente:
        if dia.month == 8:
            return gettext_noop("agosto")
        if (dia.month == 12 and dia.day >= 24) or (dia.month == 1 and dia.day <= 6):
            return gettext_noop("del 24 de diciembre al 6 de enero")
    if (dia.month, dia.day) in FESTIVOS_NACIONALES:
        return gettext_noop("festivos nacionales")
    if dia == domingo_de_pascua(dia.year) - timedelta(days=2):
        return gettext_noop("festivos nacionales")
    if dia in festivos:
        return gettext_noop("festivos del despacho")
    return None


def _sumar_meses(dia, meses):
    indice = dia.month - 1 + meses
    anio, mes = dia.year + indice // 12, indice % 12 + 1
    return date(anio, mes, min(dia.day, calendar.monthrange(anio, mes)[1]))


def calcular(notificacion, cantidad, unidad=HABILES, *, administrativo=False, urgente=False, festivos=None):
    if unidad not in MAX_CANTIDAD:
        raise ValueError("La unidad del plazo no es válida.")
    if not 1 <= cantidad <= MAX_CANTIDAD[unidad]:
        raise ValueError(f"El plazo debe estar entre 1 y {MAX_CANTIDAD[unidad]}.")

    def motivo(dia):
        return motivo_inhabil(dia, administrativo=administrativo, urgente=urgente, festivos=festivos)

    un_dia = timedelta(days=1)
    empieza = notificacion + un_dia
    saltados = Counter()
    prorrogado = False

    if unidad == HABILES:
        actual, contados = notificacion, 0
        while contados < cantidad:
            actual += un_dia
            razon = motivo(actual)
            if razon:
                saltados[razon] += 1
            else:
                contados += 1
    else:
        actual = (
            notificacion + timedelta(days=cantidad)
            if unidad == NATURALES
            else _sumar_meses(notificacion, cantidad)
        )
        while razon := motivo(actual):
            saltados[razon] += 1
            prorrogado = True
            actual += un_dia

    gracia = None
    if not administrativo:
        gracia = actual + un_dia
        while motivo(gracia):
            gracia += un_dia
    return Resultado(actual, gracia, empieza, list(saltados.items()), prorrogado)
