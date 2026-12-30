from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.utils.dateparse import parse_date

from ..services.idiomas import guardable

FILAS = (10, 15, 20, 25, 50)  # Opciones de «filas por página» de las listas.
FILAS_POR_DEFECTO = 15


def leer_fecha(texto):
    """Fecha AAAA-MM-DD llegada en la dirección o en un formulario, o None si no sirve."""
    try:
        fecha = parse_date(texto or "")
    except ValueError:
        return None
    return fecha if fecha and 2000 <= fecha.year <= 2100 else None


def es_id(texto):
    """Si un dato de la dirección o de un formulario puede ser un identificador."""
    return bool(texto) and texto.isdecimal() and len(texto) < 19


def acceso(vista):
    """Exige haber entrado y pertenecer a un despacho."""

    @login_required
    @wraps(vista)
    def envuelta(request, *args, **kwargs):
        if not request.user.despacho_id:
            raise PermissionDenied("Tu usuario no pertenece a ningún despacho.")
        return vista(request, *args, **kwargs)

    return envuelta


def solo_admin(vista):
    @acceso
    @wraps(vista)
    def envuelta(request, *args, **kwargs):
        if not request.user.es_admin:
            raise PermissionDenied("Solo un administrador del despacho puede entrar aquí.")
        return vista(request, *args, **kwargs)

    return envuelta


class Filtro:
    """De quién son los plazos que se ven: los míos si no se elige nada, los de otra persona o los de todos."""

    TODOS, NADIE = "todos", "nadie"

    def __init__(self, request):
        self.yo = request.user
        self.personas = list(self.yo.despacho.usuarios.filter(is_active=True).exclude(pk=self.yo.pk).order_by("first_name"))
        elegido = request.GET.get("de", "") or request.POST.get("de", "")
        validos = {self.TODOS, self.NADIE, *(str(p.pk) for p in self.personas)}
        self.valor = elegido if elegido in validos else ""

    @property
    def propio(self):
        return not self.valor

    @property
    def parametro(self):
        """Para conservar la elección en los enlaces: «de=todos&», o nada si son los míos."""
        return f"de={self.valor}&" if self.valor else ""

    def aplicar(self, consulta):
        if self.valor == self.TODOS:
            return consulta
        return consulta.a_cargo_de({"": self.yo.pk, self.NADIE: None}.get(self.valor, self.valor))


def paginar(request, consulta):
    elegidas = request.GET.get("filas", "")
    filas = int(elegidas) if elegidas in map(str, FILAS) else FILAS_POR_DEFECTO
    return Paginator(consulta, filas).get_page(request.GET.get("pagina"))


def cambiados(formulario):
    """Nombres de los campos que se han cambiado, para contarlos en un aviso sin enseñar su contenido."""
    return [guardable(formulario._meta.model._meta.get_field(campo).verbose_name) for campo in formulario.changed_data]
