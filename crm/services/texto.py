"""Utilidades de texto y extracción del contenido de los archivos."""

import io
import logging
import re
import unicodedata
import zipfile

from docx import Document as Word
from pypdf import PdfReader

registro = logging.getLogger("crm")
MAX_TEXTO = 400_000
MAX_DESCOMPRIMIDO = 60 * 1024 * 1024


def normalizar(texto):
    """Minúsculas, sin tildes y con espacios simples: «Gómez  Ruiz» → «gomez ruiz»."""
    plano = unicodedata.normalize("NFKD", str(texto or "").replace("\x00", ""))  # PostgreSQL no admite nulos.
    plano = "".join(c for c in plano if not unicodedata.combining(c))
    return " ".join(plano.lower().split())


def comprobar_tamano(contenido):
    """Word y Excel son archivos comprimidos: uno de 4 MB preparado a propósito puede ocupar gigas al abrirse."""
    with zipfile.ZipFile(io.BytesIO(contenido)) as comprimido:
        if sum(parte.file_size for parte in comprimido.infolist()) > MAX_DESCOMPRIMIDO:
            raise ValueError("El archivo ocupa demasiado al descomprimirlo.")


def _texto_pdf(contenido):
    partes, largo = [], 0
    for pagina in PdfReader(io.BytesIO(contenido)).pages:
        partes.append(pagina.extract_text() or "")
        largo += len(partes[-1])
        if largo > MAX_TEXTO:
            break
    return "\n".join(partes)


def extraer_texto(contenido, extension):
    """Devuelve el texto de un PDF, Word o TXT. Vacío si es una imagen o un escaneo."""
    try:
        if extension == "pdf":
            texto = _texto_pdf(contenido)
        elif extension == "docx":
            comprobar_tamano(contenido)
            documento = Word(io.BytesIO(contenido))
            partes = [p.text for p in documento.paragraphs]
            for tabla in documento.tables:
                partes += [" | ".join(c.text for c in fila.cells) for fila in tabla.rows]
            texto = "\n".join(partes)
        elif extension == "txt":
            try:
                texto = contenido.decode("utf-8-sig")
            except UnicodeDecodeError:
                texto = contenido.decode("cp1252", errors="replace")
        else:
            texto = ""
    except Exception:
        # Un archivo dañado o protegido se guarda igualmente, pero sin texto buscable.
        registro.warning("No se pudo extraer el texto de un archivo .%s", extension, exc_info=True)
        texto = ""
    return texto.replace("\x00", "").strip()[:MAX_TEXTO]


def fragmento(texto, consulta, margen=90):
    """Trozo del texto alrededor de la primera palabra encontrada, para los resultados."""
    limpio = " ".join(texto.split())
    plano = normalizar(limpio)
    palabras = normalizar(consulta).split()
    posiciones = [plano.find(p) for p in palabras if plano.find(p) >= 0]
    if not posiciones:
        return ""
    # normalizar() puede variar mínimamente la longitud; el margen absorbe la diferencia.
    inicio = max(0, min(posiciones) - margen)
    fin = min(len(limpio), min(posiciones) + margen)
    return ("…" if inicio else "") + limpio[inicio:fin].strip() + ("…" if fin < len(limpio) else "")


def resaltar(texto, citas):
    """Divide el texto en trozos [(texto, resaltado)] para señalar las frases citadas.

    Las citas pueden tener otros saltos de línea o mayúsculas; si no aparecen, no se resalta nada.
    """
    patrones = [r"\s+".join(re.escape(p) for p in cita.split()) for cita in citas if cita.strip()]
    if not patrones:
        return [(texto, False)]
    trozos = re.split(f"({'|'.join(patrones)})", texto, flags=re.IGNORECASE)
    return [(trozo, n % 2 == 1) for n, trozo in enumerate(trozos) if trozo]
