from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop
from django.views.decorators.http import require_POST

from ..forms import ActuacionForm, CorreoForm, ExpedienteForm, PreguntaForm
from ..models import Actuacion, Cliente, Documento, Expediente, Pregunta
from ..services import avisos, ia, papelera
from ..services import correo as servicio_correo
from ..services import preguntas as servicio_preguntas
from ..services.idiomas import guardable
from .comun import acceso, cambiados, es_id, paginar
from .documentos import lectura

PESTANAS = ["autos", "plazos", "preguntas", "datos"]
MAX_PREGUNTAS = 10  # Las que se enseñan.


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
        avisos.cambio(request, expediente, guardable(gettext_noop("ha añadido una anotación")), actuacion.titulo)
        messages.success(request, _("Actuación anotada."))
        return redirect(expediente)
    pestana = request.GET.get("ver")
    actuaciones = list(expediente.actuaciones.select_related("autor"))
    documentos = list(expediente.documentos.sin_texto())  # El texto se carga solo para el que se abre.
    # Se abre el documento elegido; si no hay ninguno, el que espera confirmación o el más reciente.
    abierto = next((d for d in documentos if str(d.pk) == request.GET.get("doc")), None)
    abierto = abierto or next((d for d in documentos if d.plazos_por_confirmar), None) or next(iter(documentos), None)
    preguntas, frases = [], []
    if pestana == "preguntas":
        preguntas = list(expediente.preguntas.select_related("usuario")[:MAX_PREGUNTAS])
        siguen = {d.pk for d in documentos}
        for cita in (cita for p in preguntas for cita in p.citas):
            cita["se_puede_abrir"] = cita["documento"] in siguen
    elif abierto and es_id(request.GET.get("pregunta")):  # Se llega desde una respuesta: se señala su frase.
        origen = expediente.preguntas.filter(pk=request.GET["pregunta"]).first()
        frases = [cita["frase"] for cita in origen.citas if cita["documento"] == abierto.pk] if origen else []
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
        **(lectura(request, abierto, frases) if abierto else {}),
        "preguntas": preguntas,
        "formulario_pregunta": PreguntaForm(),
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
        if es_id(request.GET.get("cliente")):
            inicial["cliente"] = request.GET["cliente"]
    formulario = ExpedienteForm(
        request.POST or None, instance=expediente or Expediente(despacho=request.user.despacho),
        usuario=request.user, initial=inicial,
    )
    if request.method == "POST" and formulario.is_valid():
        with transaction.atomic():
            guardado = formulario.save()
            if pk and "cliente" in formulario.changed_data:
                # También los de la papelera: al recuperarlos no deben volver a la ficha del cliente anterior.
                for documento in Documento.todos.filter(expediente=guardado):
                    documento.cliente = guardado.cliente
                    documento.save()
        if guardado.responsable != anterior:
            avisos.asignacion(request, guardado, anterior)
        elif formulario.changed_data:
            avisos.cambio(request, guardado, guardable(gettext_noop("ha cambiado los datos del asunto (%(campos)s)"), campos=cambiados(formulario)), "", "?ver=datos")
        messages.success(request, _("Cambios guardados.") if pk else _("Expediente %(numero)s abierto.") % {"numero": guardado.numero})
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
        nombre = guardable(Expediente.Estado(estado).label)
        Actuacion.anotar(expediente, request.user, guardable(gettext_noop("El expediente pasa a «%(estado)s»"), estado=nombre))
        avisos.cambio(request, expediente, guardable(gettext_noop("ha cambiado el estado a «%(estado)s»"), estado=nombre))
        messages.success(request, _("Estado actualizado."))
    return redirect(expediente)


@acceso
@require_POST
def resumir(request, pk):
    expediente = get_object_or_404(Expediente.objects.de(request.user).select_related("cliente"), pk=pk)
    if expediente.resumen_ia and expediente.resumen_ia_huella == ia.huella_resumen(expediente):
        messages.info(request, _("El resumen ya está al día: no ha cambiado nada en el expediente."))
        return redirect(expediente)
    try:
        expediente.resumen_ia, expediente.resumen_ia_huella = ia.resumir_expediente(expediente, request.user)
    except ia.ErrorIA as error:
        messages.error(request, str(error))
    else:
        expediente.resumen_ia_en = timezone.now()
        expediente.save(update_fields=["resumen_ia", "resumen_ia_huella", "resumen_ia_en"])
        messages.success(request, _("Resumen actualizado."))
    return redirect(expediente)


@acceso
@require_POST
def preguntar(request, pk):
    expediente = get_object_or_404(Expediente.objects.de(request.user).select_related("cliente"), pk=pk)
    formulario = PreguntaForm(request.POST)
    if not formulario.is_valid():
        messages.error(request, _("Escribe una pregunta de 300 caracteres como máximo."))
    else:
        try:
            nueva = servicio_preguntas.preguntar(expediente, request.user, formulario.cleaned_data["texto"])[1]
        except ia.ErrorIA as error:
            messages.error(request, str(error))
        else:
            if not nueva:
                messages.info(request, _("Ya tenías esta respuesta y nada ha cambiado, así que no se ha gastado otra consulta."))
    return redirect(f"{expediente.get_absolute_url()}?ver=preguntas")


@acceso
@require_POST
def borrar_pregunta(request, pk):
    pregunta = get_object_or_404(Pregunta, pk=pk, expediente__in=Expediente.objects.de(request.user))
    pregunta.delete()
    return redirect(f"{pregunta.expediente.get_absolute_url()}?ver=preguntas")


@acceso
def correo(request, pk):
    """Correo para el cliente. Se escribe a mano o con ayuda de la IA y se envía desde aquí."""
    expediente = get_object_or_404(Expediente.objects.de(request.user).select_related("cliente", "despacho"), pk=pk)
    aqui = redirect("expediente_correo", pk=pk)
    accion = request.POST.get("accion")
    guardado = expediente.correo_ia or {}
    formulario = CorreoForm(request.POST if accion else None, initial=guardado, completo=accion in (None, "enviar"))
    if accion == "recuperar":
        expediente.correo_ia = guardado.get("anterior")
        expediente.save(update_fields=["correo_ia"])
        return aqui
    if accion and formulario.is_valid():
        # Primero se guarda: si falla la IA o el envío, no se pierde lo escrito.
        escrito = formulario.cleaned_data
        anterior = guardado.get("anterior")
        expediente.correo_ia = {**escrito, "anterior": anterior} if anterior else escrito
        expediente.save(update_fields=["correo_ia"])
        try:
            if accion == "redactar":
                nuevo = ia.redactar_correo(expediente, request.user, **escrito)
                expediente.correo_ia = {**nuevo, "anterior": escrito}
                messages.success(request, _("Texto redactado. Revísalo antes de enviarlo."))
            elif accion == "enviar":
                servicio_correo.enviar_a_cliente(expediente, request.user, **escrito)
                expediente.correo_ia = None
                messages.success(request, _("Correo enviado a %(email)s.") % {"email": expediente.cliente.email})
            else:
                messages.success(request, _("Borrador guardado."))
        except (ia.ErrorIA, servicio_correo.ErrorCorreo) as error:
            messages.error(request, str(error))
            return aqui
        expediente.save(update_fields=["correo_ia"])
        if accion != "enviar":
            return aqui
        avisos.cambio(request, expediente, guardable(gettext_noop("ha enviado un correo al cliente")))
        return redirect(expediente)
    texto = f"{guardado.get('asunto', '')}\n{guardado.get('cuerpo', '')}"
    anterior = guardado.get("anterior")
    dudosas = []
    if anterior:  # Solo hay que desconfiar de las fechas que haya puesto la IA.
        conocido = f"{ia.datos_correo(expediente, '')}\n{anterior['asunto']}\n{anterior['cuerpo']}"
        dudosas = ia.fechas_sin_respaldo(texto, conocido)
    return render(request, "crm/expedientes/correo.html", {
        "expediente": expediente, "formulario": formulario, "correo_activo": settings.CORREO_ACTIVO,
        "se_puede_recuperar": bool(anterior and any(anterior.values())),
        "por_revisar": ia.POR_REVISAR in texto, "fechas_dudosas": dudosas,
    })


@acceso
@require_POST
def eliminar(request, pk):
    expediente = get_object_or_404(Expediente.objects.de(request.user), pk=pk)
    papelera.eliminar(expediente)
    avisos.papelera(request, [expediente])
    messages.success(request, _("El expediente %(numero)s está en la papelera, con sus documentos.") % {"numero": expediente.numero})
    return redirect("expedientes")


@acceso
@require_POST
def borrar_actuacion(request, pk):
    actuacion = get_object_or_404(
        Actuacion, pk=pk, expediente__in=Expediente.objects.de(request.user)
    )
    actuacion.delete()
    avisos.cambio(request, actuacion.expediente, guardable(gettext_noop("ha borrado una anotación")), actuacion.titulo)
    messages.success(request, _("Actuación borrada."))
    return redirect(actuacion.expediente)
