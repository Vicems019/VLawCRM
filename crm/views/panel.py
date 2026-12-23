from datetime import timedelta

from django.db import connection
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone

from ..models import Cliente, Documento, Expediente, Plazo
from ..services.texto import fragmento
from .comun import acceso


@acceso
def panel(request):
    hoy = timezone.localdate()
    pendientes = Plazo.objects.de(request.user).pendientes().select_related("expediente__cliente")
    expedientes = Expediente.objects.de(request.user).select_related("cliente")
    documentos = Documento.objects.de(request.user)
    return render(request, "crm/panel.html", {
        "hoy": hoy,
        "vencidos": pendientes.filter(vence__lt=hoy),
        "proximos": pendientes.filter(vence__gte=hoy, vence__lte=hoy + timedelta(days=30))[:8],
        "por_confirmar": [
            d for d in documentos.filter(analisis__isnull=False).select_related("expediente", "cliente")
            if d.plazos_por_confirmar
        ][:5],
        "recientes": expedientes.order_by("-actualizado")[:6],
        "total_en_curso": expedientes.filter(estado__in=Expediente.EN_CURSO).count(),
        "total_semana": pendientes.filter(vence__gte=hoy, vence__lte=hoy + timedelta(days=7)).count(),
        "total_clientes": Cliente.objects.de(request.user).filter(estado=Cliente.Estado.ACTIVO).count(),
        "total_documentos": documentos.count(),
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
