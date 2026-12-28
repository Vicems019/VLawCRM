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
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop, override

from ..models import Aviso, Expediente, Plazo
from . import correo
from .idiomas import ORIGEN, guardable, mostrar

DIAS_ANTES = 3  # Lo mismo que marca como urgente la agenda.
SIN_MOVIMIENTO = timedelta(days=3)
REINTENTO = timedelta(days=2)
Tipo = Aviso.Tipo


def _crear(usuario, autor, tipo, hecho, detalle="", expediente=None, destino=""):
    """`hecho` también viaja por correo, así que no debe llevar datos del cliente. `detalle` se queda en la campanita."""
    if usuario and usuario != autor and usuario.is_active:
        detalle = guardable(gettext_noop(": «%(que)s»"), que=detalle) if detalle else ""
        mensaje = guardable("%(autor)s %(hecho)s%(detalle)s", autor=str(autor), hecho=hecho, detalle=detalle)
        with override(ORIGEN):
            return Aviso.objects.create(
                usuario=usuario, autor=autor, tipo=tipo, mensaje=mensaje, hecho=mostrar(hecho)[:200],
                texto=mostrar(mensaje)[:300], expediente=expediente, destino=destino,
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
    pasado = (
        guardable(gettext_noop("ha pasado este expediente a %(persona)s"), persona=str(nuevo)) if nuevo
        else guardable(gettext_noop("ha dejado este expediente sin responsable"))
    )
    _enviar(
        request,
        _crear(anterior, autor, Tipo.CAMBIO, pasado, "", expediente),
        _crear(nuevo, autor, Tipo.ASIGNADO, guardable(gettext_noop("te ha asignado este expediente")), "", expediente),
    )


def cambio_de_cliente(request, cliente, campos):
    """Un aviso por responsable, aunque lleve varios expedientes de ese cliente."""
    expedientes = (
        cliente.expedientes.filter(eliminado_en__isnull=True, estado__in=Expediente.EN_CURSO, responsable__isnull=False)
        .select_related("responsable").order_by("responsable", "-id").distinct("responsable")
    )
    hecho = guardable(gettext_noop("ha cambiado los datos del cliente (%(campos)s)"), campos=campos)
    _enviar(request, *[_crear(e.responsable, request.user, Tipo.CAMBIO, hecho, "", e) for e in expedientes])


def papelera(request, expedientes, recuperados=False):
    """Sin enlace al expediente mientras esté en la papelera: no se puede abrir."""
    hecho = (
        gettext_noop("ha recuperado de la papelera el expediente %(numero)s") if recuperados
        else gettext_noop("ha enviado a la papelera el expediente %(numero)s")
    )
    _enviar(request, *[
        _crear(
            e.responsable, request.user, Tipo.CAMBIO, guardable(hecho, numero=e.numero), e.titulo,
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
        cuando = guardable({
            0: gettext_noop("vence hoy y sigue pendiente"), 1: gettext_noop("vence mañana y sigue pendiente"),
        }.get(plazo.dias_restantes, gettext_noop("vence en %(dias)s días y sigue pendiente")), dias=plazo.dias_restantes)
        sin_cambios = guardable(gettext_noop(". Sin cambios desde hace %(dias)s días"), dias=parado.days)
        mensaje = guardable(
            gettext_noop("«%(tramite)s» %(cuando)s%(detalle)s"), tramite=plazo.titulo, cuando=cuando,
            detalle=sin_cambios if parado >= SIN_MOVIMIENTO else "",
        )
        nuevos.append(Aviso(
            usuario_id=plazo.expediente.responsable_id, tipo=Tipo.VENCE, plazo=plazo, expediente=plazo.expediente,
            destino="?ver=plazos", mensaje=mensaje, texto=mostrar(mensaje)[:300],
        ))
    Aviso.objects.bulk_create(nuevos, ignore_conflicts=True)


def _saludo(persona):
    return _("Hola, %(nombre)s:") % {"nombre": persona.first_name or persona}


def _despedida(enlace):
    return _("Para dejar de recibir estos correos, quita tu dirección en Ajustes:") + "\n" + enlace(reverse("ajustes"))


def probar_correo(persona, enlace):
    correo.enviar(EmailMessage(
        _("Correo de prueba de %(aplicacion)s") % {"aplicacion": settings.NOMBRE_APP},
        "\n\n".join([_saludo(persona), _("Los avisos por correo funcionan. Te llegarán a esta dirección."), _despedida(enlace)]),
        settings.CORREO_REMITENTE, [persona.email],
    ))


def enlaces(request):
    """Función que completa una ruta interna con la dirección pública de la aplicación."""
    if settings.URL_PUBLICA:
        return lambda ruta: f"{settings.URL_PUBLICA}{ruta}"
    return request.build_absolute_uri


def _frase(aviso):
    """Quién, qué y en qué expediente, sin datos del cliente ni títulos: el correo viaja fuera del despacho."""
    hecho = mostrar(aviso.mensaje["datos"].get("hecho")) if aviso.mensaje else aviso.hecho
    datos = {"autor": aviso.autor or _("Alguien del despacho"), "hecho": hecho or _("ha hecho cambios")}
    if not aviso.expediente:
        return "%(autor)s %(hecho)s" % datos
    datos["numero"] = aviso.expediente.numero
    if aviso.tipo == Tipo.ASIGNADO:
        return _("%(autor)s te ha asignado el expediente %(numero)s") % datos
    if aviso.tipo == Tipo.VENCE:
        return _("Se acerca un plazo del expediente %(numero)s") % datos
    return _("Expediente %(numero)s: %(autor)s %(hecho)s") % datos


def _linea(aviso, enlace):
    vence = _(": vence el %(dia)s") % {"dia": f"{aviso.plazo.vence:%d/%m/%Y}"} if aviso.plazo else ""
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
            with override(persona.idioma):  # El de quien lo recibe, no el de quien ha hecho el cambio.
                asunto = _frase(suyos[0]) if len(suyos) == 1 else _("Tienes %(cuantos)s avisos en %(aplicacion)s") % {
                    "cuantos": len(suyos), "aplicacion": settings.NOMBRE_APP,
                }
                cuerpo = "\n\n".join([_saludo(persona), *[_linea(a, enlace) for a in suyos], _despedida(enlace)])
            try:
                correo.enviar(EmailMessage(asunto, cuerpo, settings.CORREO_REMITENTE, [persona.email]))
            except correo.ErrorCorreo:  # Ya queda en el registro; se repetirá con la tarea diaria.
                continue
            Aviso.objects.filter(pk__in=[a.pk for a in suyos]).update(enviado_en=timezone.now())
