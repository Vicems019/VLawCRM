from django.conf import settings
from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _

from ..forms import ImportarForm
from ..models import Importacion
from ..services import importacion as servicio
from .comun import solo_admin

PLANTILLAS = {
    "clientes": (
        ("nombre", "apellidos", "nif", "email", "telefono", "direccion", "ciudad"),
        "Ana;Ejemplo Prueba;00000001R;ana@example.com;600000000;Calle Inventada 1;Sevilla",
    ),
    "expedientes": (
        ("numero", "titulo", "nombre", "apellidos", "nif", "jurisdiccion", "estado", "organo", "autos",
         "parte_contraria", "fecha_apertura"),
        "2025/0101;Reclamación de cantidad;Ana;Ejemplo Prueba;00000001R;Civil;En trámite;"
        "Juzgado de Primera Instancia n.º 1;100/2025;Empresa Ficticia SL;15/09/2025",
    ),
}


def _etiquetas(tipo):
    return servicio.ETIQUETAS_EXPEDIENTE if tipo == "expedientes" else servicio.ETIQUETAS


@solo_admin
def subir(request, tipo):
    formulario = ImportarForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and formulario.is_valid():
        archivo = formulario.cleaned_data["archivo"]
        extension = archivo.name.rsplit(".", 1)[-1].lower()
        if extension not in ("csv", "xlsx"):
            formulario.add_error("archivo", _("Sube un archivo .xlsx o .csv."))
        elif archivo.size > settings.MAX_SUBIDA_MB * 1024 * 1024:
            formulario.add_error("archivo", _("El archivo supera los %(max_subida_mb)s MB.") % {"max_subida_mb": settings.MAX_SUBIDA_MB})
        else:
            try:
                columnas, filas = servicio.preparar(archivo.read(), extension, request.user.despacho, tipo)
            except servicio.ErrorImportacion as error:
                formulario.add_error("archivo", str(error))
            else:
                borrador = Importacion.objects.create(
                    despacho=request.user.despacho, usuario=request.user, tipo=tipo,
                    nombre_archivo=archivo.name[:200], columnas=columnas, filas=filas,
                )
                return redirect("importacion", borrador.pk)
    return render(request, "crm/importar/subir.html", {
        "formulario": formulario, "de_expedientes": tipo == "expedientes", "subir": f"{tipo}_importar", "plantilla": f"{tipo}_plantilla",
        "anteriores": Importacion.objects.de(request.user).filter(tipo=tipo, confirmada_en__isnull=False)[:10],
    })


@solo_admin
def revisar(request, pk):
    importacion = get_object_or_404(Importacion.objects.de(request.user), pk=pk)
    if request.method == "POST":
        decisiones = {
            f["fila"]: request.POST.get(f"fila_{f['fila']}") for f in importacion.filas
        }
        validas = {k: v for k, v in decisiones.items() if v in ("unir", "nuevo", "omitir")}
        try:
            servicio.confirmar(importacion, validas, request.user)
        except servicio.ErrorImportacion as error:
            messages.error(request, str(error))
        else:
            messages.success(request, _("Importación terminada."))
        return redirect("importacion", importacion.pk)
    cuenta = {e: 0 for e in ("nuevo", "posible", "duplicado", "repetido", "existente", "error")}
    for fila in importacion.filas:
        cuenta[fila["estado"]] += 1
    return render(request, "crm/importar/revisar.html", {
        "importacion": importacion, "de_expedientes": importacion.tipo == "expedientes", "lista": importacion.tipo,
        "subir": f"{importacion.tipo}_importar", "cuenta": cuenta,
        "duplicados": cuenta["duplicado"] + cuenta["repetido"],
        "expedientes_nuevos": sum(f["crea_expediente"] for f in importacion.filas),
        "reconocidas": [str(_etiquetas(importacion.tipo)[c]) for c in importacion.columnas],
    })


@solo_admin
def plantilla(request, tipo):
    columnas, ejemplo = PLANTILLAS[tipo]
    titulos = ";".join(str(_etiquetas(tipo)[c]) for c in columnas)
    return HttpResponse(
        f"\ufeff{titulos}\r\n{ejemplo}\r\n", content_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="plantilla-{tipo}.csv"'},
    )
