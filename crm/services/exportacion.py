"""Exportación de clientes. Lleva solo los datos que se elijan, con los títulos que entiende la importación."""

import csv
import io

from django.utils.translation import gettext as _
from openpyxl import Workbook

from .importacion import ETIQUETAS

FIJOS = ("nombre", "apellidos")
OPCIONALES = ("nif", "email", "telefono", "direccion", "ciudad")  # Ni notas, ni expedientes, ni documentos.
POR_DEFECTO = ("nif", "email", "telefono")
FORMATOS = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
}


def exportar(clientes, datos, formato):
    """Devuelve el contenido del archivo."""
    campos = [*FIJOS, *(c for c in OPCIONALES if c in datos)]
    titulos = [str(ETIQUETAS[c]) for c in campos]
    filas = [[getattr(cliente, c) for c in campos] for cliente in clientes]
    return {"xlsx": _xlsx, "csv": _csv, "txt": _txt}[formato](titulos, filas)


def _xlsx(titulos, filas):
    libro = Workbook()
    hoja = libro.active
    hoja.title = _("Clientes")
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
