from django.conf import settings
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from ..forms import CorreoAvisosForm, FestivoForm, UsuarioNuevoForm
from ..models import Cliente, Documento, Expediente, Festivo, UsoIA, Usuario
from ..services import demo, ia, papelera
from .comun import acceso, solo_admin

FICHAS = {"cliente": Cliente, "expediente": Expediente, "documento": Documento}


@acceso
def ajustes(request):
    """Cada persona cambia su contraseña; el resto de apartados son del administrador."""
    correo = CorreoAvisosForm(request.POST if "email" in request.POST else None, instance=request.user)
    if "email" in request.POST:
        if correo.is_valid():
            correo.save()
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
    consultas = []
    if request.user.es_admin:
        consultas = list(UsoIA.objects.de(request.user).select_related("usuario")[:8])
        for uso in consultas:
            uso.coste = ia.coste(uso)
    return render(request, "crm/ajustes/inicio.html", {
        "consultas": consultas, "correo": correo, "correo_activo": settings.CORREO_ACTIVO,
        "clave": clave, "festivo": FestivoForm(), "festivos": request.user.despacho.festivos.all(),
    })


@solo_admin
@require_POST
def festivos(request):
    if request.POST.get("borrar", "").isdigit():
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
        "consultas_ia": UsoIA.objects.de(request.user).select_related("usuario")[:15],
    })


@solo_admin
@require_POST
def cambiar_usuario(request, pk):
    usuario = get_object_or_404(Usuario, pk=pk, despacho=request.user.despacho)
    if usuario == request.user:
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
        messages.success(request, f"{ficha} vuelve a estar en su sitio.")
    return redirect("papelera")


@solo_admin
@require_POST
def restaurar_demo(request):
    if not request.user.despacho.es_demo:
        messages.error(request, "Este despacho no es de demostración.")
        return redirect("ajustes")
    demo.cargar_datos(request.user.despacho)
    messages.success(request, "La demostración vuelve a estar como al principio.")
    return redirect("panel")
