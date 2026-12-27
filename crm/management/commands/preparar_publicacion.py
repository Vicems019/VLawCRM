"""Paso previo a cada publicación en Vercel (ver `buildCommand` en vercel.json)."""

import os

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, connection, transaction

from crm.models import Usuario
from crm.services import demo


def cerrar_api_publica():
    """Supabase ofrece por su API las tablas del esquema public. Sin políticas de acceso, así nadie las lee.

    La aplicación no se ve afectada: entra como propietaria de las tablas.
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND NOT rowsecurity")
        for (tabla,) in cursor.fetchall():
            cursor.execute(f"ALTER TABLE public.{connection.ops.quote_name(tabla)} ENABLE ROW LEVEL SECURITY")


def preparar_plataforma(contrasena):
    """Usuario técnico, sin despacho, que da de alta despachos en /admin/. Solo si se define su contraseña."""
    if not contrasena:
        return
    if len(contrasena) < 12:
        raise CommandError("PLATAFORMA_PASSWORD debe tener al menos 12 caracteres.")
    persona, _ = Usuario.objects.get_or_create(username="plataforma")
    persona.is_staff = persona.is_superuser = True
    if not persona.check_password(contrasena):
        persona.set_password(contrasena)
    persona.save()


class Command(BaseCommand):
    help = "Comprueba la configuración, actualiza las tablas y crea la demostración si no existe."

    def handle(self, *args, **opciones):
        if os.environ.get("VERCEL_ENV") != "production":
            self.stdout.write("No es la publicación principal: no se toca la base de datos.")
            return
        if len(os.environ["DEMO_PASSWORD"]) < 10:
            raise CommandError("DEMO_PASSWORD debe tener al menos 10 caracteres.")
        if settings.DATABASES["default"]["PASSWORD"].startswith("["):
            raise CommandError("En DATABASE_URL falta cambiar el texto entre corchetes por la contraseña de la base.")
        try:
            call_command("migrate", interactive=False, stdout=self.stdout)
        except OperationalError as error:
            raise CommandError(f"No se puede entrar en la base de datos. Revisa DATABASE_URL. Detalle: {error}") from error
        cerrar_api_publica()
        try:
            with transaction.atomic():
                demo.preparar(os.environ["DEMO_PASSWORD"])
        except settings.ERRORES_ALMACEN as error:
            raise CommandError(f"No se pueden guardar archivos. Revisa las variables S3_. Detalle: {error}") from error
        preparar_plataforma(os.environ.get("PLATAFORMA_PASSWORD", ""))
        self.stdout.write(self.style.SUCCESS("Base de datos y demostración listas."))
