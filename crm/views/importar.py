from django.conf import settings
from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _

from ..forms import ImportarForm
from ..models import Importacion
from ..services import importacion as servicio
from .comun import solo_admin

COLUMNAS_PLANTILLA = (
    "nombre", "apellidos", "nif", "email", "telefono", "ciudad", "numero", "titulo", "jurisdiccion", "organo", "autos",
    "parte_contraria", "fecha_apertura",
)
PLANTILLA = (
    "\r\nAna;Ejemplo Prueba;00000001R;ana@example.com;600000000;Sevilla;2025/0101;Reclamación de cantidad;Civil;"
    "Juzgado de Primera Instancia n.º 1;100/2025;Empresa Ficticia SL;15/09/2025\r\n"
)


@solo_admin
def subir(request):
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
                columnas, filas = servicio.preparar(archivo.read(), extension, request.user.despacho)
            except servicio.ErrorImportacion as error:
                formulario.add_error("archivo", str(error))
            else:
                borrador = Importacion.objects.create(
                    despacho=request.user.despacho, usuario=request.user,
                    nombre_archivo=archivo.name[:200], columnas=columnas, filas=filas,
                )
                return redirect("importacion", borrador.pk)
    return render(request, "crm/importar/subir.html", {
        "formulario": formulario,
        "anteriores": Importacion.objects.de(request.user).filter(confirmada_en__isnull=False)[:10],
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
    cuenta = {e: 0 for e in ("nuevo", "posible", "duplicado", "repetido", "error")}
    for fila in importacion.filas:
        cuenta[fila["estado"]] += 1
    return render(request, "crm/importar/revisar.html", {
        "importacion": importacion, "cuenta": cuenta,
        "duplicados": cuenta["duplicado"] + cuenta["repetido"],
        "expedientes_nuevos": sum(f["crea_expediente"] for f in importacion.filas),
        "reconocidas": [str(servicio.ETIQUETAS[c]) for c in importacion.columnas],
    })


@solo_admin
def plantilla(request):
    respuesta = HttpResponse("\ufeff" + ";".join(str(servicio.ETIQUETAS[c]) for c in COLUMNAS_PLANTILLA) + PLANTILLA, content_type="text/csv; charset=utf-8")
    respuesta["Content-Disposition"] = 'attachment; filename="plantilla-importacion.csv"'
    return respuesta
