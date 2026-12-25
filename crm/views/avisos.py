from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..models import Aviso, Documento
from ..services import acceso as intentos
from ..services import avisos as servicio
from .comun import acceso, paginar

EN_LA_CAMPANITA = 6


@acceso
def lista(request):
    """Página completa o, con ?corto, lo último para el desplegable de la campanita."""
    avisos = Aviso.objects.de(request.user).select_related("expediente__cliente")
    por_confirmar = (
        Documento.objects.de(request.user).a_cargo_de(request.user).con_plazos_por_confirmar().sin_texto()
        .select_related("expediente", "cliente")
    )
    if "corto" in request.GET:
        return render(request, "crm/piezas/avisos.html", {
            "avisos": avisos[:EN_LA_CAMPANITA], "por_confirmar": por_confirmar[:3], "corto": True,
        })
    pagina = paginar(request, avisos)
    return render(request, "crm/avisos.html", {
        "pagina": pagina, "avisos": pagina, "por_confirmar": por_confirmar[:10],
        "sin_leer": avisos.sin_leer().exists(),
    })


@acceso
def abrir(request, pk):
    aviso = get_object_or_404(Aviso.objects.de(request.user).select_related("expediente"), pk=pk)
    if not aviso.leido_en:
        aviso.leido_en = timezone.now()
        aviso.save(update_fields=["leido_en"])
    return redirect(f"{aviso.expediente.get_absolute_url()}{aviso.destino}" if aviso.expediente else "avisos")


@acceso
@require_POST
def leer_todos(request):
    Aviso.objects.de(request.user).sin_leer().update(leido_en=timezone.now())
    return redirect("avisos")


def tarea_diaria(request):
    """La llama Vercel cada mañana. Es pública, pero repetirla no cambia nada ni devuelve datos."""
    intentos.limpiar()
    servicio.revisar_vencimientos()
    servicio.enviar_pendientes(servicio.enlaces(request))
    return JsonResponse({"estado": "ok"})
