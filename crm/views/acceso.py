from django.contrib.auth.views import LoginView
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode

from ..services import acceso


class Entrar(LoginView):
    redirect_authenticated_user = True

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        intentos = acceso.abrir(request.POST.get("username", "")[:150])
        formulario = self.get_form()
        if acceso.bloqueado(intentos) and not acceso.captcha_resuelto(intentos, request.POST.get("altcha")):
            # Ni se mira la contraseña: así no se puede saber si era la buena.
            return self.rechazar(formulario, intentos, falta_captcha="altcha" in request.POST)
        if formulario.is_valid():
            if intentos.pk:
                intentos.delete()
            return self.form_valid(formulario)
        if formulario.non_field_errors():
            acceso.anotar_fallo(intentos)
        return self.rechazar(formulario, intentos, incorrecta=True)

    def rechazar(self, formulario, intentos, **extra):
        bloqueado = acceso.bloqueado(intentos)
        return self.render_to_response(self.get_context_data(
            form=formulario, bloqueado=bloqueado, max_fallos=acceso.MAX_FALLOS,
            quedan=max(acceso.MAX_FALLOS - intentos.fallos, 0),
            disponible=acceso.disponible_a_las(intentos) if bloqueado else None, hoy=timezone.localdate(),
            captcha=acceso.crear_captcha(intentos) if bloqueado else None, **extra,
        ))


def entrar_en_admin(request):
    """El panel técnico usa la misma entrada, para que tenga el mismo límite de intentos."""
    if request.user.is_authenticated:
        raise PermissionDenied("Tu usuario no puede entrar en el panel técnico.")
    destino = request.GET.get("next") or reverse("admin:index")
    return HttpResponseRedirect(f"{reverse('entrar')}?{urlencode({'next': destino})}")
