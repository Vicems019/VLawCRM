from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop, ngettext
from django.views.decorators.http import require_POST

from ..forms import CalculadoraForm, DocumentoForm, SubidaForm
from ..models import Actuacion, Aviso, Cliente, Documento, Expediente, Plazo
from ..services import avisos, ia, papelera
from ..services.archivos import ErrorArchivo, crear_documento
from ..services.idiomas import guardable
from ..services.texto import fragmento, resaltar
from .comun import acceso, leer_fecha, paginar

MIME = {
    "pdf": "application/pdf", "txt": "text/plain; charset=utf-8", "png": "image/png", "webp": "image/webp",
    "jpg": "image/jpeg", "jpeg": "image/jpeg",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


@acceso
def lista(request):
    consulta, categoria = request.GET.get("q", "").strip(), request.GET.get("categoria", "")
    documentos = Documento.objects.de(request.user).buscar(consulta).select_related("cliente", "expediente")
    if not consulta:  # Al buscar sí hace falta, para enseñar el trozo encontrado.
        documentos = documentos.sin_texto()
    if categoria in Documento.Categoria.values:
        documentos = documentos.filter(categoria=categoria)
    pagina = paginar(request, documentos)
    if consulta:
        for documento in pagina:
            documento.fragmento = fragmento(documento.texto, consulta)
    return render(request, "crm/documentos/lista.html", {
        "pagina": pagina, "consulta": consulta, "categoria": categoria,
        "categorias": Documento.Categoria.choices,
    })


@acceso
def subir(request):
    formulario = SubidaForm(
        request.POST or None, request.FILES or None, usuario=request.user,
        initial={"destino": request.GET.get("destino", "")},
    )
    if request.method == "POST" and formulario.is_valid():
        destino = formulario.cleaned_data["destino"]
        expediente = None
        if destino.startswith("e"):
            expediente = get_object_or_404(Expediente.objects.de(request.user), pk=destino[1:])
            cliente = expediente.cliente
        else:
            cliente = get_object_or_404(Cliente.objects.de(request.user), pk=destino[1:])
        guardados = []
        for archivo in formulario.cleaned_data["archivos"]:
            try:
                documento, repetido = crear_documento(
                    archivo=archivo, cliente=cliente, expediente=expediente, usuario=request.user,
                    categoria=formulario.cleaned_data["categoria"],
                )
            except ErrorArchivo as error:
                messages.error(request, str(error))
                continue
            guardados.append(documento)
            if repetido:
                messages.warning(
                    request, _("«%(nombre)s» es idéntico a «%(nombre2)s», que ya estaba guardado.") % {"nombre": documento.nombre, "nombre2": repetido.nombre}
                )
        if guardados:
            cuantos = len(guardados)
            if expediente:
                hecho = guardable(
                    gettext_noop("ha añadido un documento") if cuantos == 1 else gettext_noop("ha añadido %(cuantos)s documentos"),
                    cuantos=cuantos,
                )
                avisos.cambio(
                    request, expediente, hecho, guardados[0].nombre if cuantos == 1 else "",
                    f"?doc={guardados[0].pk}", Aviso.Tipo.DOCUMENTO,
                )
            messages.success(
                request, _("Documento guardado.") if cuantos == 1 else _("%(cuantos)s documentos guardados.") % {"cuantos": cuantos}
            )
            if cuantos == 1:
                return redirect(guardados[0])
            return redirect(expediente or cliente)
    return render(request, "crm/documentos/subir.html", {"formulario": formulario})


def lectura(request, documento, frases=()):
    """Lo que hace falta para mostrar un documento con sus plazos propuestos y su vista previa."""
    propuestas = []
    via = "administrativa" if documento.expediente and documento.expediente.es_administrativo else "judicial"
    # Mientras nadie diga cuándo se notificó, se parte de la fecha del documento y se advierte.
    fecha_documento = leer_fecha((documento.analisis or {}).get("fecha_documento"))
    if fecha_documento and fecha_documento > timezone.localdate():
        fecha_documento = None
    datos = {
        "notificado": request.GET.get("notificado") or (fecha_documento.isoformat() if fecha_documento else ""),
        "urgente": request.GET.get("urgente", ""),
    }
    for indice, plazo in enumerate((documento.analisis or {}).get("plazos", [])):
        propuesta = {**plazo, "indice": indice, "resultado": None}
        if plazo["estado"] == "propuesto" and datos["notificado"]:
            calculo = CalculadoraForm(
                {**datos, "cantidad": plazo["cantidad"], "unidad": plazo["unidad"], "via": via}
            )
            if calculo.is_valid():
                propuesta["resultado"] = calculo.calcular(request.user.despacho)
            else:
                propuesta["error"] = _("Revisa la fecha o el plazo: no se puede calcular.")
        propuestas.append(propuesta)
    return {
        "propuestas": propuestas,
        "fecha_supuesta": bool(datos["notificado"]) and not request.GET.get("notificado"),
        "hay_propuestos": any(p["estado"] == "propuesto" for p in propuestas),
        "trozos": resaltar(documento.texto, [*frases, *(p["cita"] for p in propuestas)]),
        "ver_original": documento.se_ve_en_pantalla and (not documento.texto or "original" in request.GET),
        **datos,
    }


def _volver(request, documento):
    """Vuelve a la pantalla desde la que se pulsó, con los plazos encontrados a la vista si los hay."""
    ancla = "#plazos-leidos" if (documento.analisis or {}).get("plazos") else ""
    if request.POST.get("volver") == "expediente" and documento.expediente:
        return redirect(f"{documento.expediente.get_absolute_url()}?doc={documento.pk}{ancla}")
    return redirect(f"{documento.get_absolute_url()}{ancla}")


@acceso
def ficha(request, pk):
    documento = get_object_or_404(
        Documento.objects.de(request.user).select_related("cliente", "expediente", "subido_por"), pk=pk
    )
    anterior = documento.expediente
    formulario = DocumentoForm(request.POST or None, instance=documento, usuario=request.user)
    if request.method == "POST" and formulario.is_valid():
        formulario.save()
        if formulario.changed_data:
            for expediente in {anterior, documento.expediente} - {None}:  # Si cambia de sitio, a los dos.
                avisos.cambio(request, expediente, guardable(gettext_noop("ha cambiado la ficha de un documento")), documento.nombre)
        messages.success(request, _("Cambios guardados."))
        return redirect(documento)

    return render(request, "crm/documentos/ficha.html", {
        "documento": documento, "formulario": formulario, "hoy": timezone.localdate(), **lectura(request, documento),
    })


@acceso
def abrir(request, pk):
    """Entrega el archivo solo a quien pertenece al despacho."""
    documento = get_object_or_404(Documento.objects.de(request.user), pk=pk)
    descargar = "descargar" in request.GET or not documento.se_ve_en_pantalla
    nombre = f"{documento.nombre}.{documento.extension}"
    if settings.ARCHIVOS_EN_S3:
        modo = "attachment" if descargar else "inline"
        limpio = "".join(c for c in nombre if c.isascii() and (c.isalnum() or c in " .-_")) or "documento"
        return HttpResponseRedirect(documento.archivo.storage.url(documento.archivo.name, parameters={
            "ResponseContentDisposition": f'{modo}; filename="{limpio}"',
            "ResponseContentType": MIME[documento.extension],
        }))
    try:
        archivo = documento.archivo.open("rb")
    except FileNotFoundError as error:
        raise Http404("El archivo ya no está disponible.") from error
    return FileResponse(
        archivo, as_attachment=descargar, filename=nombre, content_type=MIME[documento.extension]
    )


@acceso
@require_POST
def analizar(request, pk):
    documento = get_object_or_404(Documento.objects.de(request.user), pk=pk)
    try:
        analisis = ia.analizar_documento(documento, request.user)
    except ia.ErrorIA as error:
        messages.error(request, str(error))
        return _volver(request, documento)
    ia.respetar_guardados(analisis["plazos"], documento)
    documento.analisis, documento.analizado_en = analisis, timezone.now()
    if documento.categoria == Documento.Categoria.OTRO:
        documento.categoria = analisis["categoria"]
    # Solo esto: mientras la IA leía, otra persona ha podido cambiar el resto de la ficha.
    documento.save(update_fields=["analisis", "analizado_en", "categoria", "actualizado"])
    if documento.expediente:
        avisos.cambio(
            request, documento.expediente, guardable(gettext_noop("ha leído un documento con IA")), documento.nombre, f"?doc={documento.pk}"
        )
    cuantos = len(documento.plazos_por_confirmar)
    texto = _("Documento leído. Revisa los datos antes de usarlos.")
    if cuantos:
        texto += " " + ngettext(
            "Hay un plazo: decide si lo añades a la agenda.", "Hay %(cuantos)s plazos: decide cuáles añades a la agenda.", cuantos
        ) % {"cuantos": cuantos}
    messages.success(request, texto)
    return _volver(request, documento)


@acceso
@require_POST
def resolver_plazo(request, pk, indice):
    """Guarda o descarta un plazo propuesto por la IA. Siempre lo decide una persona."""
    with transaction.atomic():
        documento = get_object_or_404(Documento.objects.de(request.user).select_for_update(), pk=pk)
        plazos = (documento.analisis or {}).get("plazos", [])
        if indice >= len(plazos) or plazos[indice]["estado"] != "propuesto":
            messages.warning(request, _("Ese plazo ya estaba revisado."))
            return _volver(request, documento)
        propuesto = plazos[indice]
        if request.POST.get("accion") == "descartar":
            propuesto["estado"] = "descartado"
            documento.save()
            if documento.expediente:
                avisos.cambio(
                    request, documento.expediente, guardable(gettext_noop("ha descartado un plazo propuesto por la IA")),
                    propuesto["tramite"], f"?doc={documento.pk}",
                )
            messages.success(request, _("Plazo descartado."))
            return _volver(request, documento)
        if not documento.expediente:
            messages.error(request, _("Antes de guardar un plazo, asigna el documento a un expediente."))
            return _volver(request, documento)
        # Se recalcula aquí: nunca se confía en la fecha que llegue del navegador.
        calculo = CalculadoraForm({
            "notificado": request.POST.get("notificado"), "urgente": request.POST.get("urgente"),
            "cantidad": propuesto["cantidad"], "unidad": propuesto["unidad"],
            "via": "administrativa" if documento.expediente.es_administrativo else "judicial",
        })
        if not calculo.is_valid():
            messages.error(request, _("Indica una fecha de notificación válida."))
            return _volver(request, documento)
        resultado = calculo.calcular(request.user.despacho)
        Plazo.objects.create(
            expediente=documento.expediente, documento=documento, titulo=propuesto["tramite"][:200],
            vence=resultado.vence, notificado=calculo.cleaned_data["notificado"],
            explicacion=resultado.explicacion(), cita=propuesto["cita"], creado_por=request.user,
        )
        propuesto["estado"] = "guardado"
        documento.save()
        vence = f"{resultado.vence:%d/%m/%Y}"
        Actuacion.anotar(
            documento.expediente, request.user, guardable(gettext_noop("Plazo confirmado: %(tramite)s"), tramite=propuesto["tramite"]),
            guardable(gettext_noop("Vence el %(vence)s. Sale del documento «%(nombre)s»."), vence=vence, nombre=documento.nombre),
            Actuacion.Tipo.NOTIFICACION,
        )
        avisos.cambio(
            request, documento.expediente, guardable(gettext_noop("ha añadido un plazo que vence el %(vence)s"), vence=vence),
            propuesto["tramite"], "?ver=plazos", Aviso.Tipo.PLAZO,
        )
    messages.success(request, _("Añadido a la agenda: vence el %(vence)s.") % {"vence": vence})
    return _volver(request, documento)


@acceso
@require_POST
def eliminar(request, pk):
    documento = get_object_or_404(Documento.objects.de(request.user), pk=pk)
    papelera.eliminar(documento)
    messages.success(request, _("«%(nombre)s» está en la papelera.") % {"nombre": documento.nombre})
    if documento.expediente:
        avisos.cambio(request, documento.expediente, guardable(gettext_noop("ha enviado un documento a la papelera")), documento.nombre)
        return redirect(documento.expediente)
    return redirect(documento.cliente)
