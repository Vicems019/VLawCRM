"""Exportación de clientes y de expedientes. Lleva solo los datos que se elijan, con los títulos que entiende la importación."""

import csv
import io

from django.utils.translation import gettext as _
from openpyxl import Workbook

from ..models import Expediente
from .importacion import ETIQUETAS, ETIQUETAS_EXPEDIENTE

# Ni notas, ni descripciones, ni documentos.
TIPOS = {
    "clientes": {
        "etiquetas": ETIQUETAS, "fijos": ("nombre", "apellidos"),
        "opcionales": ("nif", "email", "telefono", "direccion", "ciudad"),
        "por_defecto": ("nif", "email", "telefono"),
    },
    "expedientes": {
        "etiquetas": ETIQUETAS_EXPEDIENTE, "fijos": ("numero", "titulo", "nombre", "apellidos"),
        "opcionales": ("nif", "jurisdiccion", "estado", "organo", "autos", "parte_contraria", "fecha_apertura"),
        "por_defecto": ("nif", "jurisdiccion", "estado", "organo", "autos", "fecha_apertura"),
    },
}
FORMATOS = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
}


def exportar(tipo, fichas, datos, formato):
    """Devuelve el contenido del archivo."""
    opciones = TIPOS[tipo]
    campos = [*opciones["fijos"], *(c for c in opciones["opcionales"] if c in datos)]
    titulos = [str(opciones["etiquetas"][c]) for c in campos]
    filas = [[_valor(ficha, c) for c in campos] for ficha in fichas]
    if formato == "xlsx":
        return _xlsx(titulos, filas, _("Expedientes") if tipo == "expedientes" else _("Clientes"))
    return {"csv": _csv, "txt": _txt}[formato](titulos, filas)


def _valor(ficha, campo):
    if isinstance(ficha, Expediente):
        if campo in ("nombre", "apellidos", "nif"):
            return getattr(ficha.cliente, campo)
        if campo in ("jurisdiccion", "estado"):
            return str(getattr(ficha, f"get_{campo}_display")())
        if campo == "fecha_apertura":
            return f"{ficha.fecha_apertura:%d/%m/%Y}"
    return getattr(ficha, campo)


def _xlsx(titulos, filas, nombre):
    libro = Workbook()
    hoja = libro.active
    hoja.title = nombre
    for fila in [titulos, *filas]:
        hoja.append(fila)
    for celda in (c for fila in hoja.iter_rows() for c in fila if c.data_type == "f"):
        celda.data_type = "s"  # Un nombre que empieza por «=» es texto, no una fórmula.
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


def _inofensivo(valor):
    """Excel ejecutaría como fórmula un texto que empiece así. Los teléfonos con prefijo se dejan igual."""
    if valor.startswith("+") and valor[1:].replace(" ", "").isdigit():
        return valor
    return f"'{valor}" if valor.startswith(("=", "+", "-", "@", "\t", "\r")) else valor


def _csv(titulos, filas):
    salida = io.StringIO()
    escritor = csv.writer(salida, delimiter=";")
    escritor.writerow(titulos)
    escritor.writerows([_inofensivo(v) for v in fila] for fila in filas)
    return salida.getvalue().encode("utf-8-sig")  # La marca inicial hace que Excel lea bien las tildes.


def _txt(titulos, filas):
    fichas = ("\r\n".join(f"{t}: {v}" for t, v in zip(titulos, fila) if v) for fila in filas)
    return "\r\n\r\n".join(fichas).encode("utf-8-sig") + b"\r\n"
