"""Importación de clientes y expedientes desde Excel o CSV.

Dos pasos: `preparar` lee el archivo y clasifica cada fila sin tocar la base de datos;
`confirmar` guarda lo elegido en una sola transacción, así que entra todo o no entra nada.
"""

import csv
import io
from datetime import date, datetime

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, override
from openpyxl import load_workbook

from ..models import Cliente, Expediente, Importacion
from .nif import limpiar_nif, nif_valido
from .texto import comprobar_tamano, normalizar

MAX_FILAS = 1000

# Nombres de columna que reconocemos, ya normalizados.
COLUMNAS = {
    "nombre": ["nombre", "cliente", "razon social", "nombre o razon social", "nombre cliente", "nombre completo",
        "name", "client", "company name", "full name"],
    "apellidos": ["apellidos", "apellido",
        "surname", "last name"],
    "nif": ["nif", "dni", "cif", "nie", "nif/cif", "dni/nif", "dni/cif", "nif, nie o cif", "documento",
        "tax id", "id number"],
    "email": ["email", "correo", "e-mail", "correo electronico", "mail"],
    "telefono": ["telefono", "movil", "tlf", "tel", "telefono movil",
        "phone", "mobile"],
    "direccion": ["direccion", "domicilio",
        "address"],
    "ciudad": ["ciudad", "poblacion", "localidad", "municipio",
        "city", "town"],
    "numero": ["numero", "expediente", "n expediente", "no expediente", "numero expediente", "num expediente",
               "numero de expediente", "referencia", "ref",
        "case number", "case no", "reference"],
    "titulo": ["asunto", "titulo", "titulo del asunto", "nombre del asunto",
        "matter", "subject"],
    "jurisdiccion": ["jurisdiccion", "orden", "materia", "area",
        "area of law", "jurisdiction"],
    "organo": ["organo", "juzgado", "organo judicial", "tribunal",
        "court"],
    "autos": ["autos", "numero de autos", "n autos", "no autos", "procedimiento",
        "court file number", "court file no", "docket number"],
    "parte_contraria": ["parte contraria", "contrario", "contraria",
        "opposing party"],
    "fecha_apertura": ["fecha de apertura", "fecha apertura", "apertura", "fecha alta", "fecha",
        "opening date", "opened", "date"],
}
ETIQUETAS = {
    "nombre": gettext_lazy("Nombre"), "apellidos": gettext_lazy("Apellidos"), "nif": gettext_lazy("NIF"), "email": gettext_lazy("Correo"), "telefono": gettext_lazy("Teléfono"),
    "direccion": gettext_lazy("Dirección"), "ciudad": gettext_lazy("Ciudad"), "numero": gettext_lazy("N.º de expediente"), "titulo": gettext_lazy("Asunto"),
    "jurisdiccion": gettext_lazy("Jurisdicción"), "organo": gettext_lazy("Órgano"), "autos": gettext_lazy("Autos"),
    "parte_contraria": gettext_lazy("Parte contraria"), "fecha_apertura": gettext_lazy("Fecha de apertura"),
}


class ErrorImportacion(Exception):
    """Mensaje pensado para mostrárselo tal cual al usuario."""


def _leer_filas(contenido, extension):
    if extension == "xlsx":
        try:
            comprobar_tamano(contenido)
            hoja = load_workbook(io.BytesIO(contenido), read_only=True, data_only=True).worksheets[0]
        except Exception as error:
            raise ErrorImportacion(_("No hemos podido abrir el Excel. Comprueba que no esté dañado.")) from error
        filas = hoja.iter_rows(values_only=True, max_row=MAX_FILAS + 2, max_col=60)
        return [[_celda(c) for c in fila] for fila in filas]
    try:
        texto = contenido.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = contenido.decode("cp1252", errors="replace")
    texto = texto.replace("\x00", "")
    primera = texto.split("\n", 1)[0]
    separador = max(";,\t", key=primera.count)
    try:
        return [[c.strip() for c in fila] for fila in csv.reader(io.StringIO(texto), delimiter=separador)]
    except csv.Error as error:
        raise ErrorImportacion(_("No hemos podido leer el CSV. Guárdalo de nuevo desde Excel.")) from error


def _celda(valor):
    if valor is None:
        return ""
    if isinstance(valor, (datetime, date)):
        return valor.strftime("%d/%m/%Y")
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    return str(valor).strip()


def _reconocer_columnas(cabecera):
    encontradas = {}
    for posicion, titulo in enumerate(cabecera):
        limpio = normalizar(titulo).replace("º", "").replace("°", "").replace(".", "").strip()
        for campo, nombres in COLUMNAS.items():
            if campo not in encontradas and limpio in nombres:
                encontradas[campo] = posicion
                break
    return encontradas


def leer_fecha(texto):
    for formato in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%y"):
        try:
            return datetime.strptime(texto, formato).date()
        except ValueError:
            continue
    return None


def _jurisdiccion(texto):
    plano = normalizar(texto)
    if plano in ("laboral", "social"):
        return Expediente.Jurisdiccion.SOCIAL
    for idioma, _nombre in settings.LANGUAGES:  # El archivo puede estar en otro idioma que la pantalla.
        with override(idioma):
            for valor, etiqueta in Expediente.Jurisdiccion.choices:
                if plano and (plano == valor or normalizar(etiqueta).startswith(plano)):
                    return valor
    return None


def preparar(contenido, extension, despacho):
    """Devuelve (columnas reconocidas, filas clasificadas) sin guardar nada."""
    crudas = [f for f in _leer_filas(contenido, extension) if any(f)]
    if len(crudas) < 2:
        raise ErrorImportacion(_("El archivo no tiene datos. La primera fila debe llevar los títulos de columna."))
    if len(crudas) - 1 > MAX_FILAS:
        raise ErrorImportacion(_("El archivo supera las %(max_filas)s filas. Divídelo en varios.") % {"max_filas": MAX_FILAS})
    columnas = _reconocer_columnas(crudas[0])
    if "nombre" not in columnas:
        raise ErrorImportacion(_("No encontramos la columna del cliente. Llámala «Nombre» o «Cliente»."))

    existentes = list(Cliente.objects.filter(despacho=despacho))
    por_nif = {c.nif: c for c in existentes if c.nif}
    por_nombre = {normalizar(c.nombre_completo): c for c in existentes}
    # Incluye la papelera: su número de expediente sigue reservado.
    numeros = set(Expediente.todos.filter(despacho=despacho).values_list("numero", flat=True))
    vistos_nif, vistos_nombre, vistos_numero = {}, {}, set()

    filas = []
    for indice, cruda in enumerate(crudas[1:], start=2):
        datos = {c: (cruda[p] if p < len(cruda) else "") for c, p in columnas.items()}
        fila = {"fila": indice, "datos": datos, "avisos": [], "estado": "nuevo", "cliente_id": None,
                "igual_que_fila": None, "crea_expediente": False}
        filas.append(fila)
        if not datos["nombre"]:
            fila["estado"] = "error"
            fila["avisos"].append(_("Falta el nombre del cliente."))
            continue
        demasiado_largo = next(
            (c for c, v in datos.items() if len(v) > _maximo(c)), None
        )
        if demasiado_largo:
            fila["estado"] = "error"
            fila["avisos"].append(_("El campo «%(campo)s» es demasiado largo.") % {"campo": ETIQUETAS[demasiado_largo]})
            continue

        nif = limpiar_nif(datos.get("nif"))
        if nif and not nif_valido(nif):
            fila["avisos"].append(_("El NIF no es válido: revísalo. Se importará sin él."))
            datos["nif"] = nif = ""
        elif "nif" in datos:
            datos["nif"] = nif
        if datos.get("email"):
            try:
                validate_email(datos["email"])
            except ValidationError:
                fila["avisos"].append(_("El correo no es válido. Se importará sin él."))
                datos["email"] = ""

        nombre = normalizar(f"{datos['nombre']} {datos.get('apellidos', '')}")
        if nif and nif in por_nif:
            fila.update(estado="duplicado", cliente_id=por_nif[nif].pk)
            fila["avisos"].append(_("Mismo NIF que %(nif)s, que ya está en el despacho.") % {"nif": por_nif[nif]})
        elif nif and nif in vistos_nif:
            fila.update(estado="repetido", igual_que_fila=vistos_nif[nif])
            fila["avisos"].append(_("Mismo cliente que la fila %(fila)s.") % {"fila": vistos_nif[nif]})
        elif nombre in por_nombre and not (nif and por_nombre[nombre].nif):
            fila.update(estado="posible", cliente_id=por_nombre[nombre].pk)
            fila["avisos"].append(_("Ya hay un cliente con ese nombre. Decide si es la misma persona."))
        elif nombre in vistos_nombre and not (nif and vistos_nombre[nombre][1]):
            fila.update(estado="posible", igual_que_fila=vistos_nombre[nombre][0])
            fila["avisos"].append(_("Mismo nombre que la fila %(fila)s. Decide si es la misma persona.") % {"fila": vistos_nombre[nombre][0]})
        if nif:
            vistos_nif.setdefault(nif, indice)
        vistos_nombre.setdefault(nombre, (indice, nif))

        if datos.get("titulo"):
            numero = datos.get("numero", "")
            if numero and (numero in numeros or numero in vistos_numero):
                fila["avisos"].append(_("El expediente %(numero)s ya existe: no se volverá a crear.") % {"numero": numero})
            else:
                fila["crea_expediente"] = True
                vistos_numero.add(numero)
            if datos.get("jurisdiccion") and not _jurisdiccion(datos["jurisdiccion"]):
                fila["avisos"].append(_("No reconocemos la jurisdicción «%(jurisdiccion)s»: quedará como Civil.") % {"jurisdiccion": datos['jurisdiccion']})
            if datos.get("fecha_apertura") and not leer_fecha(datos["fecha_apertura"]):
                fila["avisos"].append(_("No entendemos la fecha de apertura: quedará la de hoy."))
    return columnas, filas


def _maximo(campo):
    modelo = Cliente if campo in ("nombre", "apellidos", "nif", "email", "telefono", "direccion", "ciudad") else Expediente
    return getattr(modelo._meta.get_field(campo), "max_length", None) or 200


def confirmar(importacion, decisiones, usuario):
    """Guarda la importación. `decisiones`: {fila: "unir" | "nuevo" | "omitir"}."""
    with transaction.atomic():
        importacion = Importacion.objects.select_for_update().get(pk=importacion.pk)
        if importacion.confirmada_en:
            raise ErrorImportacion(_("Esta importación ya se había confirmado."))
        informe = {"clientes": 0, "expedientes": 0, "unidos": 0, "omitidos": 0, "errores": 0}
        clientes_por_fila = {}
        for fila in importacion.filas:
            datos, indice = fila["datos"], fila["fila"]
            if fila["estado"] == "error":
                informe["errores"] += 1
                continue
            decision = decisiones.get(indice) or ("nuevo" if fila["estado"] == "nuevo" else "unir")
            if fila["estado"] in ("duplicado", "repetido") and decision == "nuevo":
                decision = "unir"  # Con el mismo NIF nunca se crea una segunda ficha.
            if decision == "omitir":
                informe["omitidos"] += 1
                continue

            cliente = None
            if decision == "unir":
                if fila["cliente_id"]:
                    cliente = Cliente.objects.filter(
                        pk=fila["cliente_id"], despacho=importacion.despacho
                    ).first()
                else:
                    cliente = clientes_por_fila.get(fila["igual_que_fila"])
                    if not cliente and datos.get("nif"):
                        # La primera fila con ese NIF se omitió, pero otra pudo crearlo.
                        cliente = Cliente.objects.filter(
                            despacho=importacion.despacho, nif=datos["nif"]
                        ).first()
            if cliente:
                informe["unidos"] += 1
            else:
                nif = datos.get("nif", "")
                if nif and Cliente.objects.filter(despacho=importacion.despacho, nif=nif).exists():
                    raise ErrorImportacion(
                        _("El cliente de la fila %(indice)s se ha dado de alta mientras revisabas. No se ha importado nada: vuelve a subir el archivo.") % {"indice": indice}
                    )
                cliente = Cliente.objects.create(
                    despacho=importacion.despacho,
                    tipo=Cliente.Tipo.EMPRESA if nif and nif[0] in "ABCDEFGHJNPQRSUVW" else Cliente.Tipo.PERSONA,
                    **{c: datos.get(c, "") for c in
                       ("nombre", "apellidos", "nif", "email", "telefono", "direccion", "ciudad")},
                )
                informe["clientes"] += 1
            clientes_por_fila[indice] = cliente

            if fila["crea_expediente"]:
                numero = datos.get("numero", "")
                if numero and Expediente.todos.filter(despacho=importacion.despacho, numero=numero).exists():
                    raise ErrorImportacion(
                        _("El expediente %(numero)s se ha creado mientras revisabas. No se ha importado nada: vuelve a subir el archivo.") % {"numero": numero}
                    )
                Expediente.objects.create(
                    despacho=importacion.despacho, cliente=cliente, numero=numero, titulo=datos["titulo"],
                    jurisdiccion=_jurisdiccion(datos.get("jurisdiccion", "")) or Expediente.Jurisdiccion.CIVIL,
                    organo=datos.get("organo", ""), autos=datos.get("autos", ""),
                    parte_contraria=datos.get("parte_contraria", ""),
                    fecha_apertura=leer_fecha(datos.get("fecha_apertura", "")) or timezone.localdate(),
                    responsable=usuario,
                )
                informe["expedientes"] += 1
        importacion.informe = informe
        importacion.confirmada_en = timezone.now()
        importacion.save(update_fields=["informe", "confirmada_en"])
    return informe
