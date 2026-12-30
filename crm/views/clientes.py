from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from ..forms import ClienteForm
from ..models import Cliente, Expediente, Exportacion
from ..services import avisos, exportacion, papelera
from ..services.idiomas import original
from ..services.importacion import ETIQUETAS, MAX_FILAS
from .comun import acceso, cambiados, es_id, paginar, solo_admin


@acceso
def lista(request):
    consulta, estado = request.GET.get("q", "").strip(), request.GET.get("estado", "")
    clientes = Cliente.objects.de(request.user).buscar(consulta)
    if estado in Cliente.Estado.values:
        clientes = clientes.filter(estado=estado)
    clientes = clientes.annotate(
        en_curso=Count(
            "expedientes",
            filter=Q(expedientes__estado__in=Expediente.EN_CURSO, expedientes__eliminado_en__isnull=True),
        )
    ).order_by("nombre", "apellidos", "pk")  # Al agrupar, Django descarta el orden del modelo.
    return render(request, "crm/clientes/lista.html", {
        "pagina": paginar(request, clientes), "consulta": consulta, "estado": estado,
        "estados": Cliente.Estado.choices,
    })


@acceso
def ficha(request, pk):
    cliente = get_object_or_404(Cliente.objects.de(request.user), pk=pk)
    return render(request, "crm/clientes/ficha.html", {
        "cliente": cliente,
        "expedientes": cliente.expedientes.prefetch_related("plazos"),
        "documentos": cliente.documentos.sin_texto().select_related("expediente"),
    })


@acceso
def editar(request, pk=None):
    cliente = get_object_or_404(Cliente.objects.de(request.user), pk=pk) if pk else None
    formulario = ClienteForm(
        request.POST or None, instance=cliente or Cliente(despacho=request.user.despacho), usuario=request.user
    )
    if request.method == "POST" and formulario.is_valid():
        guardado = formulario.save()
        if pk and formulario.changed_data:
            avisos.cambio_de_cliente(request, guardado, cambiados(formulario))
        messages.success(request, _("Cambios guardados.") if pk else _("%(guardado)s ya está dado de alta.") % {"guardado": guardado})
        return redirect(guardado)
    return render(request, "crm/clientes/formulario.html", {"formulario": formulario, "cliente": cliente})


@solo_admin
def exportar(request):
    """Descarga los clientes elegidos. Cada página lista los que caben en una importación."""
    pagina = Paginator(
        Cliente.objects.de(request.user).only("nombre", "apellidos", "estado", "ciudad"), MAX_FILAS
    ).get_page(request.GET.get("pagina"))
    datos, elegidos = list(exportacion.POR_DEFECTO), set()
    if request.method == "POST":
        elegidos = {int(pk) for pk in request.POST.getlist("cliente")[:MAX_FILAS] if es_id(pk)}
        datos = [d for d in exportacion.OPCIONALES if d in request.POST.getlist("dato")]
        formato = request.POST.get("formato")
        clientes = Cliente.objects.de(request.user).filter(pk__in=elegidos)
        if clientes and formato in exportacion.FORMATOS:
            Exportacion.objects.create(
                despacho=request.user.despacho, usuario=request.user, clientes=len(clientes), formato=formato,
                datos=", ".join(original(ETIQUETAS[d]) for d in ("nombre", *datos)),
            )
            nombre = f"clientes-{timezone.localdate():%Y-%m-%d}.{formato}"
            return HttpResponse(
                exportacion.exportar(clientes, datos, formato), content_type=exportacion.FORMATOS[formato],
                headers={"Content-Disposition": f'attachment; filename="{nombre}"', "Cache-Control": "no-store"},
            )
        messages.error(request, _("Marca al menos un cliente y elige el tipo de archivo."))
    return render(request, "crm/clientes/exportar.html", {
        "pagina": pagina, "elegidos": elegidos, "datos": datos,
        "opcionales": [(d, ETIQUETAS[d]) for d in exportacion.OPCIONALES],
        "anteriores": Exportacion.objects.de(request.user).select_related("usuario")[:5],
    })


@acceso
@require_POST
def eliminar(request, pk):
    cliente = get_object_or_404(Cliente.objects.de(request.user), pk=pk)
    expedientes = list(cliente.expedientes.filter(eliminado_en__isnull=True).select_related("responsable"))
    papelera.eliminar(cliente)
    avisos.papelera(request, expedientes)
    messages.success(request, _("%(cliente)s está en la papelera, con sus expedientes y documentos.") % {"cliente": cliente})
    return redirect("clientes")
