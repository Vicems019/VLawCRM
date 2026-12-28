"""Papelera: nada se borra al pulsar «Eliminar»; se puede recuperar desde Ajustes."""

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from ..models import Cliente, Documento, Expediente


def _dependientes(ficha):
    if isinstance(ficha, Cliente):
        return [Expediente.todos.filter(cliente=ficha), Documento.todos.filter(cliente=ficha)]
    if isinstance(ficha, Expediente):
        return [Documento.todos.filter(expediente=ficha)]
    return []


@transaction.atomic
def eliminar(ficha):
    """Manda a la papelera la ficha y lo que cuelga de ella, con la misma marca de tiempo."""
    ahora = timezone.now()
    for grupo in _dependientes(ficha):
        grupo.filter(eliminado_en__isnull=True).update(eliminado_en=ahora)
    type(ficha).todos.filter(pk=ficha.pk).update(eliminado_en=ahora)


@transaction.atomic
def recuperar(ficha):
    """Recupera la ficha y solo lo que se eliminó a la vez que ella.

    Devuelve un mensaje de error si no se puede recuperar, o None si ha ido bien.
    """
    if isinstance(ficha, Cliente):
        if ficha.nif and Cliente.objects.filter(despacho=ficha.despacho, nif=ficha.nif).exists():
            return _("Ya hay otro cliente activo con el mismo NIF.")
    elif ficha.cliente.eliminado_en:
        return _("Recupera antes a su cliente, que también está en la papelera.")
    elif isinstance(ficha, Documento) and ficha.expediente and ficha.expediente.eliminado_en:
        return _("Recupera antes su expediente, que también está en la papelera.")
    for grupo in _dependientes(ficha):
        grupo.filter(eliminado_en=ficha.eliminado_en).update(eliminado_en=None)
    type(ficha).todos.filter(pk=ficha.pk).update(eliminado_en=None)
    return None
