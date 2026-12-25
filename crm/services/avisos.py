"""Avisos de la campanita y sus correos.

Regla única: se avisa a la persona responsable del expediente, y nunca de lo que ha hecho ella misma.
"""

import logging
import smtplib
from collections import defaultdict
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from ..models import Aviso, Expediente, Plazo

DIAS_ANTES = 3  # Lo mismo que marca como urgente la agenda.
SIN_MOVIMIENTO = timedelta(days=3)
REINTENTO = timedelta(days=2)
Tipo = Aviso.Tipo
registro = logging.getLogger(__name__)


def _crear(usuario, autor, tipo, texto, expediente=None, destino=""):
    if usuario and usuario != autor and usuario.is_active:
        return Aviso.objects.create(
            usuario=usuario, tipo=tipo, texto=texto[:300], expediente=expediente, destino=destino
        )


def cambio(expediente, autor, texto, destino=""):
    """Anota que el expediente ha tenido movimiento y avisa a su responsable: «Daniel Robles » + texto."""
    expediente.save(update_fields=["actualizado"])
    _crear(expediente.responsable, autor, Tipo.CAMBIO, f"{autor} {texto}", expediente, destino)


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
    """Envía un correo de prueba. Devuelve el motivo si no se ha podido, o una cadena vacía."""
    try:
        send_mail(
            f"Correo de prueba de {settings.NOMBRE_APP}",
            f"Hola, {persona.first_name or persona}:\n\nLos avisos por correo funcionan. Te llegarán a esta dirección.\n"
            f"Para dejar de recibirlos, quita tu dirección en Ajustes:\n{enlace(reverse('ajustes'))}",
            settings.CORREO_REMITENTE, [persona.email],
        )
    except smtplib.SMTPAuthenticationError:
        registro.exception("El servidor de correo rechaza el usuario o la clave")
        return (
            "El servidor de correo no acepta el usuario o la clave. Revisa CORREO_USUARIO y CORREO_CLAVE: "
            "con Gmail, la clave es una contraseña de aplicación, no la de la cuenta."
        )
    except smtplib.SMTPRecipientsRefused:
        registro.exception("El servidor de correo rechaza la dirección de destino")
        return "El servidor de correo no acepta esa dirección de destino."
    except OSError as error:
        registro.exception("No se ha podido enviar el correo de prueba")
        return f"No se ha podido conectar con el servidor de correo ({type(error).__name__}). Vuelve a intentarlo."
    return ""


def enlaces(request):
    """Función que completa una ruta interna con la dirección pública de la aplicación."""
    if settings.URL_PUBLICA:
        return lambda ruta: f"{settings.URL_PUBLICA}{ruta}"
    return request.build_absolute_uri


def _linea(aviso, enlace):
    """Sin nombres ni títulos: el correo viaja fuera del despacho y basta con el número."""
    direccion = enlace(reverse("aviso", args=[aviso.pk]))
    if aviso.tipo == Tipo.ASIGNADO:
        return f"- Te han asignado el expediente {aviso.expediente.numero}.\n  {direccion}"
    vence = aviso.plazo.vence
    return f"- El expediente {aviso.expediente.numero} tiene un plazo pendiente que vence el {vence:%d/%m/%Y}.\n  {direccion}"


def enviar_pendientes(enlace, usuario=None):
    """Un correo por persona con sus asignaciones y vencimientos sin enviar. Si falla, lo repite la tarea diaria."""
    if not settings.CORREO_ACTIVO:
        return
    avisos = Aviso.objects.filter(
        tipo__in=[Tipo.ASIGNADO, Tipo.VENCE], enviado_en__isnull=True, leido_en__isnull=True,
        creado__gte=timezone.now() - REINTENTO, expediente__eliminado_en__isnull=True, plazo__cumplido_en__isnull=True,
        usuario__is_active=True,
    ).exclude(usuario__email="").order_by("creado")
    if usuario:
        avisos = avisos.filter(usuario=usuario)
    with transaction.atomic():
        por_persona = defaultdict(list)
        # El bloqueo evita que dos tareas simultáneas manden el mismo correo.
        for aviso in avisos.select_for_update(of=("self",), skip_locked=True).select_related("usuario", "expediente", "plazo"):
            por_persona[aviso.usuario].append(aviso)
        for persona, suyos in por_persona.items():
            if len(suyos) > 1:
                asunto = f"Tienes {len(suyos)} avisos en {settings.NOMBRE_APP}"
            elif suyos[0].tipo == Tipo.ASIGNADO:
                asunto = f"Te han asignado el expediente {suyos[0].expediente.numero}"
            else:
                asunto = f"Se acerca un plazo del expediente {suyos[0].expediente.numero}"
            cuerpo = "\n\n".join([
                f"Hola, {persona.first_name or persona}:", *[_linea(a, enlace) for a in suyos],
                f"Para dejar de recibir estos correos, quita tu dirección en Ajustes:\n{enlace(reverse('ajustes'))}",
            ])
            try:
                send_mail(asunto, cuerpo, settings.CORREO_REMITENTE, [persona.email])
            except OSError:  # Incluye los errores de SMTP.
                registro.exception("No se ha podido enviar un correo de avisos")
                continue
            Aviso.objects.filter(pk__in=[a.pk for a in suyos]).update(enviado_en=timezone.now())
