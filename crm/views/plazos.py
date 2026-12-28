from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..forms import CalculadoraForm, PlazoEditarForm, PlazoForm
from ..models import Actuacion, Aviso, Expediente, Plazo
from ..services import avisos
from .comun import Filtro, acceso, leer_fecha, paginar


@acceso
def lista(request):
    """Lista de vencimientos y calculadora. El cálculo va por GET: no guarda nada."""
    expediente = None
    if request.GET.get("expediente", "").isdecimal():
        expediente = Expediente.objects.de(request.user).filter(pk=request.GET["expediente"]).first()
    calculadora = CalculadoraForm(request.GET if "cantidad" in request.GET else None, initial={
        "notificado": timezone.localdate(), "cantidad": 20,
        "via": "administrativa" if expediente and expediente.es_administrativo else "judicial",
    })
    resultado = calculadora.calcular(request.user.despacho) if calculadora.is_valid() else None
    guardar = PlazoForm(usuario=request.user, initial={
        "expediente": expediente, "vence": resultado.vence if resultado else None,
    })
    ver = "cumplidos" if request.GET.get("ver") == "cumplidos" else "pendientes"
    filtro = Filtro(request)
    plazos = filtro.aplicar(Plazo.objects.de(request.user)).select_related(
        "expediente__cliente", "expediente__responsable"
    )
    plazos = plazos.filter(cumplido_en__isnull=False).order_by("-cumplido_en", "-id") if ver == "cumplidos" else plazos.pendientes()
    return render(request, "crm/plazos/lista.html", {
        "pagina": paginar(request, plazos), "ver": ver, "filtro": filtro, "calculadora": calculadora, "resultado": resultado,
        "guardar": guardar, "expediente": expediente,
    })


@acceso
@require_POST
def crear(request):
    formulario = PlazoForm(request.POST, usuario=request.user)
    if not formulario.is_valid():
        messages.error(request, "No se ha guardado el plazo. Elige un expediente, un trámite y una fecha.")
        return redirect("plazos")
    plazo = formulario.save(commit=False)
    plazo.creado_por = request.user
    calculo = CalculadoraForm(request.POST)
    if calculo.is_valid():
        resultado = calculo.calcular(request.user.despacho)
        if resultado.vence == plazo.vence:
            plazo.notificado = calculo.cleaned_data["notificado"]
            plazo.explicacion = resultado.explicacion()
    plazo.save()
    avisos.cambio(
        request, plazo.expediente, f"ha añadido un plazo que vence el {plazo.vence:%d/%m/%Y}", f": «{plazo.titulo}»",
        "?ver=plazos", Aviso.Tipo.PLAZO,
    )
    messages.success(request, f"Plazo guardado: vence el {plazo.vence:%d/%m/%Y}.")
    return redirect(f"{plazo.expediente.get_absolute_url()}?ver=plazos")


def _exigir_edicion(usuario):
    if not usuario.edita_plazos:
        raise PermissionDenied("Un administrador del despacho te ha retirado el permiso para cambiar plazos.")


@acceso
def editar(request, pk):
    plazo = get_object_or_404(Plazo.objects.de(request.user).select_related("expediente"), pk=pk)
    _exigir_edicion(request.user)
    antes = plazo.vence
    formulario = PlazoEditarForm(request.POST or None, instance=plazo)
    volver = request.POST.get("volver") or request.GET.get("volver", "")
    if request.method == "POST" and formulario.is_valid():
        if formulario.has_changed():
            if "vence" in formulario.changed_data:
                cambio = f"{request.user} cambió la fecha a mano: antes vencía el {antes:%d/%m/%Y}."
                plazo.explicacion = [cambio, *plazo.explicacion]
                Actuacion.objects.create(
                    expediente=plazo.expediente, autor=request.user, titulo=f"Plazo cambiado: {plazo.titulo}"[:200],
                    detalle=f"Vence el {plazo.vence:%d/%m/%Y}. Antes vencía el {antes:%d/%m/%Y}.",
                )
                # Con otra fecha hay que volver a avisar cuando se acerque.
                Aviso.objects.filter(plazo=plazo).delete()
            formulario.save()
            avisos.cambio(
                request, plazo.expediente, f"ha cambiado un plazo, que vence el {plazo.vence:%d/%m/%Y}", f": «{plazo.titulo}»",
                "?ver=plazos", Aviso.Tipo.PLAZO,
            )
        messages.success(request, "Plazo actualizado.")
        if volver == "expediente":
            return redirect(f"{plazo.expediente.get_absolute_url()}?ver=plazos")
        return redirect("plazos")
    return render(request, "crm/plazos/editar.html", {"plazo": plazo, "formulario": formulario, "volver": volver})


@acceso
@require_POST
def cambiar(request, pk):
    plazo = get_object_or_404(Plazo.objects.de(request.user), pk=pk)
    if request.POST.get("accion") == "borrar":
        _exigir_edicion(request.user)
        plazo.delete()
        hecho = "ha borrado"
        messages.success(request, "Plazo borrado.")
    else:
        plazo.cumplido_en = None if plazo.cumplido_en else timezone.now()
        plazo.save(update_fields=["cumplido_en"])
        hecho = "ha marcado como hecho" if plazo.cumplido_en else "ha reabierto"
        messages.success(request, "Plazo cumplido." if plazo.cumplido_en else "El plazo vuelve a estar pendiente.")
    avisos.cambio(request, plazo.expediente, f"{hecho} un plazo", f": «{plazo.titulo}»", "?ver=plazos")
    if request.POST.get("volver") == "expediente":
        return redirect(f"{plazo.expediente.get_absolute_url()}?ver=plazos")
    de = Filtro(request).parametro
    if request.POST.get("volver") != "panel":
        return redirect(f"{reverse('plazos')}?{de}")
    dia = leer_fecha(request.POST.get("dia"))
    return redirect(f"{reverse('panel')}?{de}" + (f"dia={dia}#dia" if dia else ""))
