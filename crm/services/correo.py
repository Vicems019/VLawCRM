"""Envío de correos: avisos para el equipo y mensajes para los clientes."""

import logging
import smtplib
from datetime import timedelta
from email.utils import formataddr, parseaddr

from django.conf import settings
from django.core.mail import EmailMessage
from django.db import transaction
from django.utils import timezone

from ..models import Actuacion, CorreoEnviado, Despacho
from ..seguridad import anotar_fallo
from .ia import POR_REVISAR

ENVIOS_DIARIOS = 50  # Por despacho.
ENVIOS_DIARIOS_DEMO = 10  # Cualquiera con la contraseña de prueba puede enviar.
# Reservados para ejemplos: nadie recibe lo que se envía ahí.
DOMINIOS_FICTICIOS = ("example.com", "example.org", "example.net", ".example", ".test", ".invalid")
registro = logging.getLogger(__name__)


class ErrorCorreo(Exception):
    """Mensaje pensado para mostrárselo tal cual al usuario."""


def enviar(mensaje):
    """Envía un mensaje o explica con palabras corrientes por qué no se ha podido."""
    try:
        mensaje.send()
    except smtplib.SMTPAuthenticationError as error:
        # Con Gmail, CORREO_CLAVE es una contraseña de aplicación, no la de la cuenta.
        codigo = anotar_fallo("el servidor de correo rechaza CORREO_USUARIO o CORREO_CLAVE")
        raise ErrorCorreo(
            f"El correo no está bien configurado. Avisa a quien administra la aplicación (referencia {codigo})."
        ) from error
    except smtplib.SMTPRecipientsRefused as error:
        registro.exception("El servidor de correo rechaza la dirección de destino")
        raise ErrorCorreo("El servidor de correo no acepta esa dirección de destino.") from error
    except OSError as error:
        codigo = anotar_fallo("no se ha podido enviar un correo")
        raise ErrorCorreo(
            f"No se ha podido conectar con el servidor de correo. Vuelve a intentarlo (referencia {codigo})."
        ) from error


def enviar_a_cliente(expediente, usuario, asunto, cuerpo):
    """Envía el correo y lo anota en la cronología. Si el cliente responde, le llega a quien lo ha escrito."""
    cliente = expediente.cliente
    if not settings.CORREO_ACTIVO:
        raise ErrorCorreo("El envío de correos no está activado en el servidor. El borrador queda guardado.")
    if not cliente.email:
        raise ErrorCorreo(f"{cliente} no tiene correo en su ficha. Añádelo y vuelve a enviarlo.")
    if cliente.email.lower().endswith(DOMINIOS_FICTICIOS):
        raise ErrorCorreo(
            f"{cliente.email} es una dirección inventada y no recibe correo. "
            "Para probar el envío, pon una tuya en la ficha del cliente."
        )
    if POR_REVISAR in f"{asunto}{cuerpo}":
        raise ErrorCorreo(f"Antes completa o quita las marcas {POR_REVISAR}.")
    limite = ENVIOS_DIARIOS_DEMO if expediente.despacho.es_demo else ENVIOS_DIARIOS
    ayer = timezone.now() - timedelta(days=1)
    with transaction.atomic():
        Despacho.bloquear(expediente.despacho_id)  # Dos envíos a la vez no se saltan el límite.
        if CorreoEnviado.objects.filter(despacho=expediente.despacho, creado__gte=ayer).count() >= limite:
            raise ErrorCorreo(f"El despacho ha llegado al límite de {limite} correos en 24 horas.")
        envio = CorreoEnviado.objects.create(despacho=expediente.despacho, usuario=usuario, expediente=expediente)
    remitente = formataddr((f"{usuario} - {expediente.despacho}", parseaddr(settings.CORREO_REMITENTE)[1]))
    try:
        enviar(EmailMessage(
            asunto, cuerpo, remitente, [cliente.email], reply_to=[usuario.email] if usuario.email else None,
        ))
    except ErrorCorreo:
        envio.delete()  # Lo que no ha salido no cuenta.
        raise
    Actuacion.objects.create(
        expediente=expediente, autor=usuario, tipo=Actuacion.Tipo.CORREO,
        titulo=f"Correo enviado: {asunto}"[:200], detalle=f"Para {cliente.email}\n\n{cuerpo}",
    )
