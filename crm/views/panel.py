from datetime import timedelta

from django.db import connection
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone

from ..models import Cliente, Documento, Expediente, Plazo
from ..services import agenda
from ..services.texto import fragmento
from .comun import acceso


@acceso
def panel(request):
    hoy = timezone.localdate()
    festivos = {f.fecha: f.nombre for f in request.user.despacho.festivos.all()}
    pendientes = Plazo.objects.de(request.user).pendientes().select_related("expediente__cliente")
    por_confirmar = [
        d for d in Documento.objects.de(request.user).filter(analisis__isnull=False)
        .select_related("expediente__cliente", "cliente") if d.plazos_por_confirmar
    ]
    return render(request, "crm/panel.html", {
        "hoy": hoy,
        "calendario": agenda.construir(hoy, pendientes, por_confirmar, festivos),
        "aviso": agenda.aviso(hoy, festivos),
        "siguientes": pendientes.filter(vence__lte=hoy + timedelta(days=30))[:8],
        "por_confirmar": por_confirmar[:3],
        "recientes": Expediente.objects.de(request.user).select_related("cliente").order_by("-actualizado")[:5],
    })


@acceso
def buscar(request):
    consulta = request.GET.get("q", "").strip()
    contexto = {"consulta": consulta}
    if consulta:
        documentos = list(
            Documento.objects.de(request.user).buscar(consulta).select_related("cliente", "expediente")[:15]
        )
        for documento in documentos:
            documento.fragmento = fragmento(documento.texto, consulta)
        contexto.update(
            clientes=Cliente.objects.de(request.user).buscar(consulta)[:10],
            expedientes=Expediente.objects.de(request.user).buscar(consulta).select_related("cliente")[:15],
            documentos=documentos,
        )
    return render(request, "crm/buscar.html", contexto)


def salud(request):
    """Comprobación pública sin datos: confirma que la base de datos responde."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return JsonResponse({"estado": "ok"})
