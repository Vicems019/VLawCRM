from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..forms import ActuacionForm, ExpedienteForm
from ..models import Actuacion, Cliente, Expediente
from ..services import ia, papelera
from .comun import acceso, paginar
from .documentos import lectura

PESTANAS = ["autos", "plazos", "datos"]


@acceso
def lista(request):
    consulta = request.GET.get("q", "").strip()
    estado, jurisdiccion = request.GET.get("estado", "en_curso"), request.GET.get("jurisdiccion", "")
    expedientes = Expediente.objects.de(request.user).buscar(consulta).select_related("cliente", "responsable")
    if estado == "en_curso":
        expedientes = expedientes.filter(estado__in=Expediente.EN_CURSO)
    elif estado in Expediente.Estado.values:
        expedientes = expedientes.filter(estado=estado)
    if jurisdiccion in Expediente.Jurisdiccion.values:
        expedientes = expedientes.filter(jurisdiccion=jurisdiccion)
    return render(request, "crm/expedientes/lista.html", {
        "pagina": paginar(request, expedientes), "consulta": consulta, "estado": estado,
        "jurisdiccion": jurisdiccion, "estados": Expediente.Estado.choices,
        "jurisdicciones": Expediente.Jurisdiccion.choices,
    })


@acceso
def ficha(request, pk):
    expediente = get_object_or_404(
        Expediente.objects.de(request.user).select_related("cliente", "responsable"), pk=pk
    )
    formulario = ActuacionForm(request.POST or None)
    if request.method == "POST" and formulario.is_valid():
        actuacion = formulario.save(commit=False)
        actuacion.expediente, actuacion.autor = expediente, request.user
        actuacion.save()
        expediente.save(update_fields=["actualizado"])
        messages.success(request, "Actuación anotada.")
        return redirect(expediente)
    pestana = request.GET.get("ver")
    actuaciones = list(expediente.actuaciones.select_related("autor"))
    documentos = list(expediente.documentos.all())
    # Se abre el documento elegido; si no hay ninguno, el que espera confirmación o el más reciente.
    abierto = next((d for d in documentos if str(d.pk) == request.GET.get("doc")), None)
    abierto = abierto or next((d for d in documentos if d.plazos_por_confirmar), None) or next(iter(documentos), None)
    indice = [{"fecha": a.fecha, "actuacion": a} for a in actuaciones]
    indice += [{"fecha": timezone.localdate(d.creado), "documento": d} for d in documentos]
    indice.sort(key=lambda linea: (linea["fecha"], "documento" in linea), reverse=True)
    return render(request, "crm/expedientes/ficha.html", {
        "expediente": expediente,
        "pestana": pestana if pestana in PESTANAS else "autos",
        "formulario": formulario,
        "indice": indice,
        "ultima": actuaciones[0] if actuaciones else None,
        "documento": abierto,
        "hoy": timezone.localdate(),
        **(lectura(request, abierto) if abierto else {}),
        "plazos": expediente.plazos.order_by("cumplido_en", "vence"),
        "estados": Expediente.Estado.choices,
    })


@acceso
def editar(request, pk=None):
    expediente = get_object_or_404(Expediente.objects.de(request.user), pk=pk) if pk else None
    inicial = {}
    if not pk:
        inicial = {"responsable": request.user.pk}
        if request.GET.get("cliente", "").isdigit():
            inicial["cliente"] = request.GET["cliente"]
    formulario = ExpedienteForm(
        request.POST or None, instance=expediente or Expediente(despacho=request.user.despacho),
        usuario=request.user, initial=inicial,
    )
    if request.method == "POST" and formulario.is_valid():
        guardado = formulario.save()
        if pk and "cliente" in formulario.changed_data:
            for documento in guardado.documentos.all():
                documento.cliente = guardado.cliente
                documento.save()
        messages.success(request, "Cambios guardados." if pk else f"Expediente {guardado.numero} abierto.")
        return redirect(guardado)
    return render(request, "crm/expedientes/formulario.html", {
        "formulario": formulario, "expediente": expediente,
        "sin_clientes": not Cliente.objects.de(request.user).exists(),
    })


@acceso
@require_POST
def cambiar_estado(request, pk):
    expediente = get_object_or_404(Expediente.objects.de(request.user), pk=pk)
    estado = request.POST.get("estado")
    if estado in Expediente.Estado.values and estado != expediente.estado:
        expediente.estado = estado
        expediente.save()
        Actuacion.objects.create(
            expediente=expediente, autor=request.user,
            titulo=f"El expediente pasa a «{expediente.get_estado_display()}»",
        )
        messages.success(request, "Estado actualizado.")
    return redirect(expediente)


@acceso
@require_POST
def resumir(request, pk):
    expediente = get_object_or_404(Expediente.objects.de(request.user).select_related("cliente"), pk=pk)
    try:
        expediente.resumen_ia = ia.resumir_expediente(expediente, request.user)
    except ia.ErrorIA as error:
        messages.error(request, str(error))
    else:
        expediente.resumen_ia_en = timezone.now()
        expediente.save()
        messages.success(request, "Resumen actualizado.")
    return redirect(expediente)


@acceso
@require_POST
def eliminar(request, pk):
    expediente = get_object_or_404(Expediente.objects.de(request.user), pk=pk)
    papelera.eliminar(expediente)
    messages.success(request, f"El expediente {expediente.numero} está en la papelera, con sus documentos.")
    return redirect("expedientes")


@acceso
@require_POST
def borrar_actuacion(request, pk):
    actuacion = get_object_or_404(
        Actuacion, pk=pk, expediente__in=Expediente.objects.de(request.user)
    )
    actuacion.delete()
    messages.success(request, "Actuación borrada.")
    return redirect(actuacion.expediente)
