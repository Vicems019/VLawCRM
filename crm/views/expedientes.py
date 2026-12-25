from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..forms import ActuacionForm, CorreoForm, ExpedienteForm
from ..models import Actuacion, Cliente, Expediente
from ..services import avisos, ia, papelera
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
        Expediente.objects.de(request.user).select_related("cliente", "responsable").prefetch_related("plazos"), pk=pk
    )
    formulario = ActuacionForm(request.POST or None)
    if request.method == "POST" and formulario.is_valid():
        actuacion = formulario.save(commit=False)
        actuacion.expediente, actuacion.autor = expediente, request.user
        actuacion.save()
        avisos.cambio(expediente, request.user, f"ha anotado «{actuacion.titulo}»")
        messages.success(request, "Actuación anotada.")
        return redirect(expediente)
    pestana = request.GET.get("ver")
    actuaciones = list(expediente.actuaciones.select_related("autor"))
    documentos = list(expediente.documentos.sin_texto())  # El texto se carga solo para el que se abre.
    # Se abre el documento elegido; si no hay ninguno, el que espera confirmación o el más reciente.
    abierto = next((d for d in documentos if str(d.pk) == request.GET.get("doc")), None)
    abierto = abierto or next((d for d in documentos if d.plazos_por_confirmar), None) or next(iter(documentos), None)
    indice = [{"fecha": a.fecha, "actuacion": a} for a in actuaciones]
    indice += [{"fecha": timezone.localdate(d.creado), "documento": d} for d in documentos]
    indice.sort(key=lambda linea: (linea["fecha"], "documento" in linea), reverse=True)
    return render(request, "crm/expedientes/ficha.html", {
        "expediente": expediente,
        "resumen_al_dia": bool(expediente.resumen_ia) and expediente.resumen_ia_huella == ia.huella_resumen(expediente),
        "pestana": pestana if pestana in PESTANAS else "autos",
        "formulario": formulario,
        "indice": indice,
        "ultima": actuaciones[0] if actuaciones else None,
        "documento": abierto,
        "hoy": timezone.localdate(),
        **(lectura(request, abierto) if abierto else {}),
        "plazos": sorted(expediente.plazos.all(), key=lambda p: p.cumplido_en is not None),
        "estados": Expediente.Estado.choices,
    })


@acceso
def editar(request, pk=None):
    expediente = get_object_or_404(Expediente.objects.de(request.user), pk=pk) if pk else None
    anterior = expediente.responsable if expediente else None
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
        if guardado.responsable != anterior:
            avisos.asignacion(request, guardado, anterior)
        elif formulario.changed_data:
            avisos.cambio(guardado, request.user, "ha cambiado los datos del asunto", "?ver=datos")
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
        avisos.cambio(expediente, request.user, f"ha cambiado el estado a «{expediente.get_estado_display()}»")
        messages.success(request, "Estado actualizado.")
    return redirect(expediente)


@acceso
@require_POST
def resumir(request, pk):
    expediente = get_object_or_404(Expediente.objects.de(request.user).select_related("cliente"), pk=pk)
    if expediente.resumen_ia and expediente.resumen_ia_huella == ia.huella_resumen(expediente):
        messages.info(request, "El resumen ya está al día: no ha cambiado nada en el expediente.")
        return redirect(expediente)
    try:
        expediente.resumen_ia, expediente.resumen_ia_huella = ia.resumir_expediente(expediente, request.user)
    except ia.ErrorIA as error:
        messages.error(request, str(error))
    else:
        expediente.resumen_ia_en = timezone.now()
        expediente.save(update_fields=["resumen_ia", "resumen_ia_huella", "resumen_ia_en"])
        messages.success(request, "Resumen actualizado.")
    return redirect(expediente)


@acceso
def correo(request, pk):
    """Borrador para el cliente. La IA lo prepara; el abogado lo corrige y lo envía desde su propio correo."""
    expediente = get_object_or_404(Expediente.objects.de(request.user).select_related("cliente", "despacho"), pk=pk)
    aqui = redirect("expediente_correo", pk=pk)
    accion = request.POST.get("accion")
    if accion == "redactar":
        try:
            expediente.correo_ia = ia.redactar_correo(
                expediente, request.user, request.POST.get("encargo", "").strip()[:300]
            )
        except ia.ErrorIA as error:
            messages.error(request, str(error))
        else:
            expediente.save(update_fields=["correo_ia"])
        return aqui
    formulario = CorreoForm(request.POST if accion else None, initial=expediente.correo_ia)
    if accion and formulario.is_valid():
        expediente.correo_ia = formulario.cleaned_data
        expediente.save(update_fields=["correo_ia"])
        if accion != "anotar":
            messages.success(request, "Borrador guardado.")
            return aqui
        if ia.POR_REVISAR in f"{formulario.cleaned_data}":
            messages.error(request, f"Antes completa o quita las marcas {ia.POR_REVISAR}.")
            return aqui
        Actuacion.objects.create(
            expediente=expediente, autor=request.user, titulo=f"Correo al cliente: {expediente.correo_ia['asunto']}",
            detalle=expediente.correo_ia["cuerpo"],
        )
        expediente.correo_ia = None
        expediente.save(update_fields=["correo_ia"])
        avisos.cambio(expediente, request.user, "ha anotado un correo al cliente")
        messages.success(request, "Correo anotado en la cronología.")
        return redirect(expediente)
    borrador = expediente.correo_ia or {}
    texto = f"{borrador.get('asunto', '')}\n{borrador.get('cuerpo', '')}"
    return render(request, "crm/expedientes/correo.html", {
        "expediente": expediente, "formulario": formulario, "borrador": borrador,
        "por_revisar": ia.POR_REVISAR in texto,
        "fechas_dudosas": ia.fechas_sin_respaldo(texto, ia.datos_correo(expediente, "")),
    })


@acceso
@require_POST
def eliminar(request, pk):
    expediente = get_object_or_404(Expediente.objects.de(request.user), pk=pk)
    papelera.eliminar(expediente)
    avisos.a_la_papelera(expediente, request.user)
    messages.success(request, f"El expediente {expediente.numero} está en la papelera, con sus documentos.")
    return redirect("expedientes")


@acceso
@require_POST
def borrar_actuacion(request, pk):
    actuacion = get_object_or_404(
        Actuacion, pk=pk, expediente__in=Expediente.objects.de(request.user)
    )
    actuacion.delete()
    avisos.cambio(actuacion.expediente, request.user, f"ha borrado «{actuacion.titulo}» de la cronología")
    messages.success(request, "Actuación borrada.")
    return redirect(actuacion.expediente)
