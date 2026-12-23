from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..forms import CalculadoraForm, DocumentoForm, SubidaForm
from ..models import Actuacion, Cliente, Documento, Expediente, Plazo
from ..services import ia, papelera
from ..services.archivos import ErrorArchivo, crear_documento
from ..services.texto import fragmento
from .comun import acceso, paginar

MIME = {
    "pdf": "application/pdf", "txt": "text/plain; charset=utf-8", "png": "image/png", "webp": "image/webp",
    "jpg": "image/jpeg", "jpeg": "image/jpeg",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


@acceso
def lista(request):
    consulta, categoria = request.GET.get("q", "").strip(), request.GET.get("categoria", "")
    documentos = Documento.objects.de(request.user).buscar(consulta).select_related("cliente", "expediente")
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
                    request, f"«{documento.nombre}» es idéntico a «{repetido.nombre}», que ya estaba guardado."
                )
        if guardados:
            if expediente:
                expediente.save(update_fields=["actualizado"])
            cuantos = len(guardados)
            messages.success(
                request, "Documento guardado." if cuantos == 1 else f"{cuantos} documentos guardados."
            )
            if cuantos == 1:
                return redirect(guardados[0])
            return redirect(f"{expediente.get_absolute_url()}?ver=documentos" if expediente else cliente)
    return render(request, "crm/documentos/subir.html", {"formulario": formulario})


@acceso
def ficha(request, pk):
    documento = get_object_or_404(
        Documento.objects.de(request.user).select_related("cliente", "expediente", "subido_por"), pk=pk
    )
    formulario = DocumentoForm(request.POST or None, instance=documento, usuario=request.user)
    if request.method == "POST" and formulario.is_valid():
        formulario.save()
        messages.success(request, "Cambios guardados.")
        return redirect(documento)

    # Con la fecha de notificación calculamos una vista previa de cada plazo propuesto.
    propuestas = []
    via = "administrativa" if documento.expediente and documento.expediente.es_administrativo else "judicial"
    datos = {"notificado": request.GET.get("notificado", ""), "urgente": request.GET.get("urgente", "")}
    for indice, plazo in enumerate((documento.analisis or {}).get("plazos", [])):
        propuesta = {**plazo, "indice": indice, "resultado": None}
        if plazo["estado"] == "propuesto" and datos["notificado"]:
            calculo = CalculadoraForm(
                {**datos, "cantidad": plazo["cantidad"], "unidad": plazo["unidad"], "via": via}
            )
            if calculo.is_valid():
                propuesta["resultado"] = calculo.calcular(request.user.despacho)
            else:
                propuesta["error"] = "Revisa la fecha o el plazo: no se puede calcular."
        propuestas.append(propuesta)
    return render(request, "crm/documentos/ficha.html", {
        "documento": documento, "formulario": formulario, "propuestas": propuestas,
        "hay_propuestos": any(p["estado"] == "propuesto" for p in propuestas), "hoy": timezone.localdate(), **datos,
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
        return redirect(documento)
    documento.analisis, documento.analizado_en = analisis, timezone.now()
    if documento.categoria == Documento.Categoria.OTRO:
        documento.categoria = analisis["categoria"]
    documento.save()
    messages.success(request, "Documento leído. Revisa los datos antes de usarlos.")
    return redirect(documento)


@acceso
@require_POST
def resolver_plazo(request, pk, indice):
    """Guarda o descarta un plazo propuesto por la IA. Siempre lo decide una persona."""
    with transaction.atomic():
        documento = get_object_or_404(Documento.objects.de(request.user).select_for_update(), pk=pk)
        plazos = (documento.analisis or {}).get("plazos", [])
        if indice >= len(plazos) or plazos[indice]["estado"] != "propuesto":
            messages.warning(request, "Ese plazo ya estaba revisado.")
            return redirect(documento)
        propuesto = plazos[indice]
        if request.POST.get("accion") == "descartar":
            propuesto["estado"] = "descartado"
            documento.save()
            messages.success(request, "Plazo descartado.")
            return redirect(documento)
        if not documento.expediente:
            messages.error(request, "Antes de guardar un plazo, asigna el documento a un expediente.")
            return redirect(documento)
        # Se recalcula aquí: nunca se confía en la fecha que llegue del navegador.
        calculo = CalculadoraForm({
            "notificado": request.POST.get("notificado"), "urgente": request.POST.get("urgente"),
            "cantidad": propuesto["cantidad"], "unidad": propuesto["unidad"],
            "via": "administrativa" if documento.expediente.es_administrativo else "judicial",
        })
        if not calculo.is_valid():
            messages.error(request, "Indica una fecha de notificación válida.")
            return redirect(documento)
        resultado = calculo.calcular(request.user.despacho)
        Plazo.objects.create(
            expediente=documento.expediente, documento=documento, titulo=propuesto["tramite"][:200],
            vence=resultado.vence, notificado=calculo.cleaned_data["notificado"],
            explicacion=resultado.explicacion(), cita=propuesto["cita"], creado_por=request.user,
        )
        propuesto["estado"] = "guardado"
        documento.save()
        Actuacion.objects.create(
            expediente=documento.expediente, autor=request.user, tipo=Actuacion.Tipo.NOTIFICACION,
            titulo=f"Plazo confirmado: {propuesto['tramite']}"[:200],
            detalle=f"Vence el {resultado.vence:%d/%m/%Y}. Sale del documento «{documento.nombre}».",
        )
    messages.success(request, f"Plazo guardado: vence el {resultado.vence:%d/%m/%Y}.")
    return redirect(documento)


@acceso
@require_POST
def eliminar(request, pk):
    documento = get_object_or_404(Documento.objects.de(request.user), pk=pk)
    papelera.eliminar(documento)
    messages.success(request, f"«{documento.nombre}» está en la papelera.")
    if documento.expediente:
        return redirect(f"{documento.expediente.get_absolute_url()}?ver=documentos")
    return redirect(documento.cliente)
