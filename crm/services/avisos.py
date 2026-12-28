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


def _crear(usuario, autor, tipo, hecho, detalle="", expediente=None, destino=""):
    """`hecho` también viaja por correo, así que no debe llevar datos del cliente. `detalle` se queda en la campanita."""
    if usuario and usuario != autor and usuario.is_active:
        return Aviso.objects.create(
            usuario=usuario, autor=autor, tipo=tipo, hecho=hecho[:200], texto=f"{autor} {hecho}{detalle}"[:300],
            expediente=expediente, destino=destino,
        )


def _enviar(request, *avisos):
    """Un solo correo por persona, cuando el cambio ya está guardado."""
    personas = {aviso.usuario for aviso in avisos if aviso and aviso.usuario.email}
    if personas and settings.CORREO_ACTIVO:
        transaction.on_commit(lambda: [enviar_pendientes(enlaces(request), usuario=persona) for persona in personas])


def cambio(request, expediente, hecho, detalle="", destino="", tipo=Tipo.CAMBIO):
    """Anota que el expediente ha tenido movimiento y avisa a su responsable, también por correo."""
    expediente.save(update_fields=["actualizado"])
    _enviar(request, _crear(expediente.responsable, request.user, tipo, hecho, detalle, expediente, destino))


def asignacion(request, expediente, anterior=None):
    """Avisa a quien recibe el expediente y a quien lo llevaba."""
    autor, nuevo = request.user, expediente.responsable
    _enviar(
        request,
        _crear(anterior, autor, Tipo.CAMBIO, f"ha pasado este expediente a {nuevo or 'nadie por ahora'}", "", expediente),
        _crear(nuevo, autor, Tipo.ASIGNADO, "te ha asignado este expediente", "", expediente),
    )


def cambio_de_cliente(request, cliente, campos):
    """Un aviso por responsable, aunque lleve varios expedientes de ese cliente."""
    expedientes = (
        cliente.expedientes.filter(eliminado_en__isnull=True, estado__in=Expediente.EN_CURSO, responsable__isnull=False)
        .select_related("responsable").order_by("responsable", "-id").distinct("responsable")
    )
    _enviar(request, *[
        _crear(e.responsable, request.user, Tipo.CAMBIO, f"ha cambiado los datos del cliente ({campos})", "", e)
        for e in expedientes
    ])


def papelera(request, expedientes, recuperados=False):
    """Sin enlace al expediente mientras esté en la papelera: no se puede abrir."""
    hecho = "ha recuperado de" if recuperados else "ha enviado a"
    _enviar(request, *[
        _crear(
            e.responsable, request.user, Tipo.CAMBIO, f"{hecho} la papelera el expediente {e.numero}", f", «{e.titulo}»",
            e if recuperados else None,
        ) for e in expedientes
    ])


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
    """Quién, qué y en qué expediente, sin datos del cliente ni títulos: el correo viaja fuera del despacho."""
    autor = aviso.autor or "Alguien del despacho"
    if not aviso.expediente:
        return f"{autor} {aviso.hecho}"
    numero = aviso.expediente.numero
    if aviso.tipo == Tipo.ASIGNADO:
        return f"{autor} te ha asignado el expediente {numero}"
    if aviso.tipo == Tipo.VENCE:
        return f"Se acerca un plazo del expediente {numero}"
    return f"Expediente {numero}: {autor} {aviso.hecho or 'ha hecho cambios'}"


def _linea(aviso, enlace):
    vence = f": vence el {aviso.plazo.vence:%d/%m/%Y}" if aviso.plazo else ""
    return f"- {_frase(aviso)}{vence}.\n  {enlace(reverse('aviso', args=[aviso.pk]))}"


def enviar_pendientes(enlace, usuario=None):
    """Un correo por persona con todo lo que aún no se le ha enviado. Si falla, lo repite la tarea diaria."""
    if not settings.CORREO_ACTIVO:
        return
    avisos = Aviso.objects.filter(
        enviado_en__isnull=True, leido_en__isnull=True,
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
