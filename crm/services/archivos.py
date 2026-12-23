"""Alta de archivos: validación, huella para detectar duplicados y texto para buscarlos."""

import hashlib

from django.conf import settings

from ..models import Documento
from .texto import extraer_texto

FIRMAS = {
    "pdf": (b"%PDF",),
    "docx": (b"PK\x03\x04",),
    "png": (b"\x89PNG",),
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
    "webp": (b"RIFF",),
    "txt": None,
}
ACEPTA = ",".join(f".{e}" for e in FIRMAS)


class ErrorArchivo(Exception):
    """Mensaje pensado para mostrárselo tal cual al usuario."""


def crear_documento(*, archivo, cliente, usuario, expediente=None, nombre="", categoria=None):
    """Guarda un archivo. Devuelve (documento, documento idéntico que ya existía o None)."""
    extension = archivo.name.rsplit(".", 1)[-1].lower() if "." in archivo.name else ""
    if extension not in FIRMAS:
        raise ErrorArchivo(f"«{archivo.name}»: solo se admiten PDF, Word (.docx), texto e imágenes.")
    if archivo.size > settings.MAX_SUBIDA_MB * 1024 * 1024:
        raise ErrorArchivo(f"«{archivo.name}» supera el máximo de {settings.MAX_SUBIDA_MB} MB por archivo.")
    contenido = archivo.read()
    archivo.seek(0)
    if not contenido:
        raise ErrorArchivo(f"«{archivo.name}» está vacío.")
    if FIRMAS[extension] and not contenido.startswith(FIRMAS[extension]):
        raise ErrorArchivo(f"«{archivo.name}» no es un archivo .{extension} válido. Puede estar dañado.")

    huella = hashlib.sha256(contenido).hexdigest()
    repetido = Documento.objects.filter(despacho=cliente.despacho, huella=huella).first()
    documento = Documento.objects.create(
        despacho=cliente.despacho, cliente=cliente, expediente=expediente,
        nombre=(nombre.strip() or archivo.name.rsplit(".", 1)[0])[:200],
        categoria=categoria or Documento.Categoria.OTRO,
        archivo=archivo, extension=extension, tamano=len(contenido), huella=huella,
        texto=extraer_texto(contenido, extension), subido_por=usuario,
    )
    return documento, repetido
