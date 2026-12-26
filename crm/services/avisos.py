"""Avisos de la campanita y sus correos.

Regla única: se avisa a la persona responsable del expediente, y nunca de lo que ha hecho ella misma.
"""

from collections import defaultdict
from datetime import timedelta

from django.conf import settings
from django.core.mail import EmailMessage
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from ..models import Aviso, Expediente, Plazo
from . import correo

DIAS_ANTES = 3  # Lo mismo que marca como urgente la agenda.
SIN_MOVIMIENTO = timedelta(days=3)
REINTENTO = timedelta(days=2)
Tipo = Aviso.Tipo
# Por correo va solo lo más relevante; el resto de cambios se ve en la campanita.
POR_CORREO = [Tipo.ASIGNADO, Tipo.DOCUMENTO, Tipo.PLAZO, Tipo.VENCE]


def _crear(usuario, autor, tipo, texto, expediente=None, destino=""):
    if usuario and usuario != autor and usuario.is_active:
        return Aviso.objects.create(
            usuario=usuario, autor=autor, tipo=tipo, texto=texto[:300], expediente=expediente, destino=destino
        )


def cambio(expediente, autor, texto, destino=""):
    """Anota que el expediente ha tenido movimiento y avisa a su responsable: «Daniel Robles » + texto."""
    expediente.save(update_fields=["actualizado"])
    _crear(expediente.responsable, autor, Tipo.CAMBIO, f"{autor} {texto}", expediente, destino)


def novedad(request, expediente, tipo, texto, destino=""):
    """Como `cambio`, pero también por correo. Para documentos y plazos nuevos."""
    expediente.save(update_fields=["actualizado"])
    responsable = expediente.responsable
    if _crear(responsable, request.user, tipo, f"{request.user} {texto}", expediente, destino):
        transaction.on_commit(lambda: enviar_pendientes(enlaces(request), usuario=responsable))


def asignacion(request, expediente, anterior=None):
    """Avisa a quien recibe el expediente, también por correo, y a quien lo llevaba."""
    autor, nuevo = request.user, expediente.responsable
    _crear(anterior, autor, Tipo.CAMBIO, f"{autor} ha pasado este expediente a {nuevo or 'nadie por ahora'}", expediente)
    if _crear(nuevo, autor, Tipo.ASIGNADO, f"{autor} te ha asignado este expediente", expediente):
        transaction.on_commit(lambda: enviar_pendientes(enlaces(request), usuario=nuevo))


def a_la_papelera(expediente, autor):
    _crear(expediente.responsable, autor, Tipo.CAMBIO, f"{autor} ha enviado a la papelera «{expediente}»")


def revisar_vencimientos():
    """Avisa de los plazos de los próximos días si el expediente está parado, o si vencen hoy o mañana."""
    hoy, ahora = timezone.localdate(), timezone.now()
    plazos = Plazo.objects.pendientes().filter(
        vence__range=(hoy, hoy + timedelta(days=DIAS_ANTES)), expediente__eliminado_en__isnull=True,
        expediente__estado__in=Expediente.EN_CURSO, expediente__responsable__is_active=True, aviso__isnull=True,
    ).select_related("expediente")
    nuevos = []
    for plazo in plazos:
        parado = ahora - max(plazo.expediente.actualizado, plazo.creado)
        if parado < SIN_MOVIMIENTO and plazo.dias_restantes > 1:
            continue
        cuando = {0: "vence hoy", 1: "vence mañana"}.get(plazo.dias_restantes, f"vence en {plazo.dias_restantes} días")
        detalle = f". Sin cambios desde hace {parado.days} días" if parado >= SIN_MOVIMIENTO else ""
        nuevos.append(Aviso(
            usuario_id=plazo.expediente.responsable_id, tipo=Tipo.VENCE, plazo=plazo, expediente=plazo.expediente,
            destino="?ver=plazos", texto=f"«{plazo.titulo[:200]}» {cuando} y sigue pendiente{detalle}",
        ))
    Aviso.objects.bulk_create(nuevos, ignore_conflicts=True)


def probar_correo(persona, enlace):
    correo.enviar(EmailMessage(
        f"Correo de prueba de {settings.NOMBRE_APP}",
        f"Hola, {persona.first_name or persona}:\n\nLos avisos por correo funcionan. Te llegarán a esta dirección.\n"
        f"Para dejar de recibirlos, quita tu dirección en Ajustes:\n{enlace(reverse('ajustes'))}",
        settings.CORREO_REMITENTE, [persona.email],
    ))


def enlaces(request):
    """Función que completa una ruta interna con la dirección pública de la aplicación."""
    if settings.URL_PUBLICA:
        return lambda ruta: f"{settings.URL_PUBLICA}{ruta}"
    return request.build_absolute_uri


def _frase(aviso):
    """Quién y qué expediente, sin datos del cliente ni títulos: el correo viaja fuera del despacho."""
    autor, numero = aviso.autor or "Alguien del despacho", aviso.expediente.numero
    return {
        Tipo.ASIGNADO: f"{autor} te ha asignado el expediente {numero}",
        Tipo.DOCUMENTO: f"{autor} ha añadido documentos al expediente {numero}",
        Tipo.PLAZO: f"{autor} ha añadido o cambiado un plazo del expediente {numero}",
        Tipo.VENCE: f"Se acerca un plazo del expediente {numero}",
    }[aviso.tipo]


def _linea(aviso, enlace):
    vence = f": vence el {aviso.plazo.vence:%d/%m/%Y}" if aviso.plazo else ""
    return f"- {_frase(aviso)}{vence}.\n  {enlace(reverse('aviso', args=[aviso.pk]))}"


def enviar_pendientes(enlace, usuario=None):
    """Un correo por persona con lo relevante que aún no se le ha enviado. Si falla, lo repite la tarea diaria."""
    if not settings.CORREO_ACTIVO:
        return
    avisos = Aviso.objects.filter(
        tipo__in=POR_CORREO, enviado_en__isnull=True, leido_en__isnull=True,
        creado__gte=timezone.now() - REINTENTO, expediente__eliminado_en__isnull=True, plazo__cumplido_en__isnull=True,
        usuario__is_active=True,
    ).exclude(usuario__email="").order_by("creado")
    if usuario:
        avisos = avisos.filter(usuario=usuario)
    with transaction.atomic():
        por_persona = defaultdict(list)
        # El bloqueo evita que dos tareas simultáneas manden el mismo correo.
        for aviso in avisos.select_for_update(of=("self",), skip_locked=True).select_related("usuario", "autor", "expediente", "plazo"):
            por_persona[aviso.usuario].append(aviso)
        for persona, suyos in por_persona.items():
            asunto = _frase(suyos[0]) if len(suyos) == 1 else f"Tienes {len(suyos)} avisos en {settings.NOMBRE_APP}"
            cuerpo = "\n\n".join([
                f"Hola, {persona.first_name or persona}:", *[_linea(a, enlace) for a in suyos],
                f"Para dejar de recibir estos correos, quita tu dirección en Ajustes:\n{enlace(reverse('ajustes'))}",
            ])
            try:
                correo.enviar(EmailMessage(asunto, cuerpo, settings.CORREO_REMITENTE, [persona.email]))
            except correo.ErrorCorreo:  # Ya queda en el registro; se repetirá con la tarea diaria.
                continue
            Aviso.objects.filter(pk__in=[a.pk for a in suyos]).update(enviado_en=timezone.now())
