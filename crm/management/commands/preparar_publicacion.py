"""Paso previo a cada publicación en Vercel (ver `buildCommand` en vercel.json)."""

import os

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, connection, transaction

from crm.models import Despacho
from crm.services import demo

NECESARIAS = (
    "SECRET_KEY", "DATABASE_URL", "DEMO_PASSWORD",
    "S3_ENDPOINT_URL", "S3_REGION", "S3_BUCKET", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY",
)


def cerrar_api_publica():
    """Supabase ofrece por su API las tablas del esquema public. Sin políticas de acceso, así nadie las lee.

    La aplicación no se ve afectada: entra como propietaria de las tablas.
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND NOT rowsecurity")
        for (tabla,) in cursor.fetchall():
            cursor.execute(f"ALTER TABLE public.{connection.ops.quote_name(tabla)} ENABLE ROW LEVEL SECURITY")


class Command(BaseCommand):
    help = "Comprueba la configuración, actualiza las tablas y crea la demostración si no existe."

    def handle(self, *args, **opciones):
        if os.environ.get("VERCEL_ENV") != "production":
            self.stdout.write("No es la publicación principal: no se toca la base de datos.")
            return
        faltan = [v for v in NECESARIAS if not os.environ.get(v)]
        if faltan:
            raise CommandError(f"Faltan estas variables en Vercel: {', '.join(faltan)}.")
        if len(os.environ["DEMO_PASSWORD"]) < 10:
            raise CommandError("DEMO_PASSWORD debe tener al menos 10 caracteres.")
        if settings.DATABASES["default"]["PASSWORD"].startswith("["):
            raise CommandError("En DATABASE_URL falta cambiar el texto entre corchetes por la contraseña de la base.")
        try:
            call_command("migrate", interactive=False, stdout=self.stdout)
        except OperationalError as error:
            raise CommandError(f"No se puede entrar en la base de datos. Revisa DATABASE_URL. Detalle: {error}")
        cerrar_api_publica()
        nueva = not Despacho.objects.filter(es_demo=True).exists()
        with transaction.atomic():
            despacho = demo.crear_despacho(os.environ["DEMO_PASSWORD"])
            if nueva:
                try:
                    demo.cargar_datos(despacho)
                except settings.ERRORES_ALMACEN as error:
                    raise CommandError(f"No se pueden guardar archivos. Revisa las variables S3_. Detalle: {error}")
        self.stdout.write(self.style.SUCCESS("Base de datos y demostración listas."))
