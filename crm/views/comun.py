from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.utils.dateparse import parse_date

FILAS = (10, 15, 20, 25, 50)  # Opciones de «filas por página» de las listas.
FILAS_POR_DEFECTO = 15


def leer_fecha(texto):
    """Fecha AAAA-MM-DD llegada en la dirección o en un formulario, o None si no sirve."""
    try:
        fecha = parse_date(texto or "")
    except ValueError:
        return None
    return fecha if fecha and 2000 <= fecha.year <= 2100 else None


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


def paginar(request, consulta):
    elegidas = request.GET.get("filas", "")
    filas = int(elegidas) if elegidas in map(str, FILAS) else FILAS_POR_DEFECTO
    return Paginator(consulta, filas).get_page(request.GET.get("pagina"))
