import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from ..forms import CorreoAvisosForm, FestivoForm, UsuarioNuevoForm
from ..models import Cliente, Documento, Expediente, Festivo, Usuario
from ..services import avisos, correo, demo, papelera
from .comun import acceso, solo_admin

FICHAS = {"cliente": Cliente, "expediente": Expediente, "documento": Documento}
ESPERA_PRUEBA = 60  # Segundos entre correos de prueba.


def _probar_correo(request):
    ahora = int(time.time())
    if not settings.CORREO_ACTIVO:
        messages.error(request, "El envío de correos no está activado en el servidor.")
    elif not request.user.email:
        messages.error(request, "Escribe primero la dirección donde quieres recibir la prueba.")
    elif ahora - request.session.get("correo_probado", 0) < ESPERA_PRUEBA:
        messages.warning(request, "Espera un minuto antes de enviar otra prueba.")
    else:
        request.session["correo_probado"] = ahora
        try:
            avisos.probar_correo(request.user, avisos.enlaces(request))
        except correo.ErrorCorreo as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"Correo de prueba enviado a {request.user.email}. Si no lo ves, mira en spam.")


@acceso
def ajustes(request):
    """Cada persona cambia su contraseña; el resto de apartados son del administrador."""
    correo = CorreoAvisosForm(request.POST if "email" in request.POST else None, instance=request.user)
    if "email" in request.POST:
        if correo.is_valid():
            correo.save()
            if "probar" in request.POST:
                _probar_correo(request)
                return redirect("ajustes")
            messages.success(request, "Correo guardado." if request.user.email else "Ya no recibirás avisos por correo.")
        else:
            messages.error(request, "Ese correo no parece válido. No se ha guardado.")
        return redirect("ajustes")
    if request.user.despacho.es_demo and request.method == "POST":
        messages.warning(request, "En la demostración no se puede cambiar la contraseña compartida.")
        return redirect("ajustes")
    clave = PasswordChangeForm(request.user, request.POST or None)
    if request.method == "POST" and clave.is_valid():
        update_session_auth_hash(request, clave.save())
        messages.success(request, "Contraseña cambiada.")
        return redirect("ajustes")
    return render(request, "crm/ajustes/inicio.html", {
        "correo": correo, "correo_activo": settings.CORREO_ACTIVO,
        "clave": clave, "festivo": FestivoForm(), "festivos": request.user.despacho.festivos.all(),
    })


@solo_admin
@require_POST
def festivos(request):
    if request.POST.get("borrar", "").isdecimal():
        Festivo.objects.filter(despacho=request.user.despacho, pk=request.POST["borrar"]).delete()
        messages.success(request, "Festivo quitado.")
        return redirect("ajustes")
    formulario = FestivoForm(request.POST)
    if formulario.is_valid():
        formulario.instance.despacho = request.user.despacho
        try:
            with transaction.atomic():
                formulario.save()
            messages.success(request, "Festivo añadido. Contará en los próximos cálculos.")
        except IntegrityError:
            messages.warning(request, "Ese día ya estaba en la lista.")
    else:
        messages.error(request, "Indica la fecha y el nombre del festivo.")
    return redirect("ajustes")


@solo_admin
def usuarios(request):
    formulario = UsuarioNuevoForm(request.POST or None)
    if request.method == "POST" and formulario.is_valid():
        formulario.instance.despacho = request.user.despacho
        nuevo = formulario.save()
        messages.success(request, f"{nuevo} ya puede entrar con el usuario «{nuevo.username}».")
        return redirect("usuarios")
    return render(request, "crm/ajustes/usuarios.html", {
        "formulario": formulario, "usuarios": request.user.despacho.usuarios.order_by("first_name"),
    })


@solo_admin
@require_POST
def cambiar_usuario(request, pk):
    usuario = get_object_or_404(Usuario, pk=pk, despacho=request.user.despacho)
    if request.POST.get("accion") == "plazos":
        usuario.puede_editar_plazos = not usuario.puede_editar_plazos
        usuario.save(update_fields=["puede_editar_plazos"])
        puede = "ya puede cambiar y borrar" if usuario.puede_editar_plazos else "ya no puede cambiar ni borrar"
        messages.success(request, f"{usuario} {puede} plazos.")
    elif usuario == request.user:
        messages.error(request, "No puedes quitarte a ti mismo el acceso.")
    elif usuario.despacho.es_demo and usuario.username in demo.USUARIOS_FIJOS:
        messages.warning(request, "Los usuarios de la demostración no se pueden desactivar.")
    else:
        usuario.is_active = not usuario.is_active
        usuario.save(update_fields=["is_active"])
        messages.success(request, f"{usuario} {'puede volver a entrar' if usuario.is_active else 'ya no puede entrar'}.")
    return redirect("usuarios")


@solo_admin
def ver_papelera(request):
    return render(request, "crm/ajustes/papelera.html", {
        "grupos": [
            (nombre, clave, FICHAS[clave].todos.de(request.user).filter(eliminado_en__isnull=False).order_by("-eliminado_en")[:100])
            for nombre, clave in (("Clientes", "cliente"), ("Expedientes", "expediente"), ("Documentos", "documento"))
        ]
    })


@solo_admin
@require_POST
def recuperar(request, clase, pk):
    ficha = get_object_or_404(
        FICHAS[clase].todos.de(request.user).filter(eliminado_en__isnull=False), pk=pk
    )
    error = papelera.recuperar(ficha)
    if error:
        messages.error(request, error)
    else:
        if clase == "documento" and ficha.expediente:
            avisos.cambio(request, ficha.expediente, "ha recuperado un documento de la papelera", f": «{ficha.nombre}»")
        elif clase != "documento":
            filtro = {"cliente": ficha} if clase == "cliente" else {"pk": ficha.pk}
            avisos.papelera(request, Expediente.objects.filter(**filtro).select_related("responsable"), recuperados=True)
        messages.success(request, f"{ficha} vuelve a estar en su sitio.")
    return redirect("papelera")


@solo_admin
@require_POST
def restaurar_demo(request):
    if not request.user.despacho.es_demo:
        messages.error(request, "Este despacho no es de demostración.")
        return redirect("ajustes")
    demo.restaurar(request.user.despacho)
    messages.success(request, "La demostración vuelve a estar como al principio.")
    return redirect("panel")
