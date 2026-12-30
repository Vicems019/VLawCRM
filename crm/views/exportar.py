from django.contrib import messages
from django.core.paginator import Paginator
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.translation import gettext as _

from ..models import Cliente, Expediente, Exportacion
from ..services import exportacion as servicio
from ..services.idiomas import original
from ..services.importacion import MAX_FILAS
from .comun import es_id, solo_admin


@solo_admin
def exportar(request, tipo):
    """Descarga los clientes o expedientes elegidos. Cada página lista los que caben en una importación."""
    de_expedientes, opciones = tipo == "expedientes", servicio.TIPOS[tipo]
    if de_expedientes:
        fichas = Expediente.objects.de(request.user).select_related("cliente")
        lista = fichas.only("numero", "titulo", "estado", "fecha_apertura", "cliente__nombre", "cliente__apellidos")
    else:
        fichas = Cliente.objects.de(request.user)
        lista = fichas.only("nombre", "apellidos", "estado", "ciudad")
    datos, elegidos = list(opciones["por_defecto"]), set()
    if request.method == "POST":
        elegidos = {int(pk) for pk in request.POST.getlist("ficha")[:MAX_FILAS] if es_id(pk)}
        datos = [d for d in opciones["opcionales"] if d in request.POST.getlist("dato")]
        formato = request.POST.get("formato")
        fichas = list(fichas.filter(pk__in=elegidos))
        if fichas and formato in servicio.FORMATOS:
            clientes = {f.cliente_id for f in fichas} if de_expedientes else fichas
            Exportacion.objects.create(
                despacho=request.user.despacho, usuario=request.user, formato=formato,
                clientes=len(clientes), expedientes=len(fichas) if de_expedientes else 0,
                datos=", ".join(
                    original(opciones["etiquetas"][d]) for d in (*opciones["fijos"], *datos) if d != "apellidos"
                ),
            )
            nombre = f"{tipo}-{timezone.localdate():%Y-%m-%d}.{formato}"
            return HttpResponse(
                servicio.exportar(tipo, fichas, datos, formato), content_type=servicio.FORMATOS[formato],
                headers={"Content-Disposition": f'attachment; filename="{nombre}"', "Cache-Control": "no-store"},
            )
        messages.error(
            request, _("Marca al menos un expediente y elige el tipo de archivo.") if de_expedientes
            else _("Marca al menos un cliente y elige el tipo de archivo."),
        )
    anteriores = Exportacion.objects.de(request.user).select_related("usuario")
    anteriores = anteriores.filter(expedientes__gt=0) if de_expedientes else anteriores.filter(expedientes=0)
    return render(request, "crm/exportar.html", {
        "pagina": Paginator(lista, MAX_FILAS).get_page(request.GET.get("pagina")),
        "de_expedientes": de_expedientes, "elegidos": elegidos, "datos": datos,
        "opcionales": [(d, opciones["etiquetas"][d]) for d in opciones["opcionales"]], "anteriores": anteriores[:5],
    })
