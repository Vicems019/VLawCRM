from datetime import timedelta

from django.db import connection
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _

from ..models import Cliente, Documento, Expediente, Plazo
from ..services import agenda
from ..services.plazos import motivo_inhabil
from ..services.texto import fragmento
from .comun import Filtro, acceso, leer_fecha

MAX_POR_CONFIRMAR = 50


def dias_semana(lunes):
    """La inicial se ve siempre; el resto del nombre, solo en pantallas anchas."""
    nombres = [date_format(lunes + timedelta(days=n), "l").capitalize() for n in range(7)]
    return [(nombre[0], nombre[1:]) for nombre in nombres]


@acceso
def panel(request):
    hoy = timezone.localdate()
    festivos = {f.fecha: f.nombre for f in request.user.despacho.festivos.all()}
    filtro = Filtro(request)
    del_despacho = Plazo.objects.de(request.user).pendientes()
    pendientes = filtro.aplicar(del_despacho).select_related("expediente__cliente", "expediente__responsable")
    por_confirmar = list(
        filtro.aplicar(Documento.objects.de(request.user)).con_plazos_por_confirmar().sin_texto()
        .select_related("expediente__cliente", "cliente")[:MAX_POR_CONFIRMAR]
    )
    elegido = leer_fecha(request.GET.get("dia"))
    motivo = motivo_inhabil(elegido, festivos=festivos) if elegido else None
    return render(request, "crm/panel.html", {
        "hoy": hoy,
        "filtro": filtro,
        "sin_responsable": del_despacho.a_cargo_de(None).count() if filtro.propio else 0,
        "calendario": agenda.construir(
            hoy, pendientes, por_confirmar, festivos, elegido=elegido,
            inicio=leer_fecha(request.GET.get("desde")),
        ),
        "dias_semana": dias_semana(agenda.lunes_de(hoy)),
        "elegido": elegido,
        "del_dia": pendientes.filter(vence=elegido) if elegido else [],
        "motivo_dia": motivo and _(motivo),
        "aviso": agenda.aviso(hoy, festivos),
        "siguientes": pendientes.filter(vence__lte=hoy + timedelta(days=30))[:8],
        "por_confirmar": por_confirmar[:3],
        "recientes": filtro.aplicar(Expediente.objects.de(request.user)).select_related("cliente").order_by("-actualizado")[:5],
    })


@acceso
def buscar(request):
    consulta = request.GET.get("q", "").strip()
    contexto = {"consulta": consulta}
    if consulta:
        documentos = list(
            Documento.objects.de(request.user).buscar(consulta).select_related("cliente", "expediente").defer("busqueda")[:15]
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
