import os

from django.core.management.base import BaseCommand, CommandError

from crm.services import demo


class Command(BaseCommand):
    help = "Crea o restaura el despacho de demostración. La contraseña se lee de DEMO_PASSWORD."

    def handle(self, *args, **opciones):
        contrasena = os.environ.get("DEMO_PASSWORD", "")
        if len(contrasena) < 10:
            raise CommandError("Define DEMO_PASSWORD con al menos 10 caracteres.")
        demo.cargar_datos(demo.crear_despacho(contrasena))
        self.stdout.write(self.style.SUCCESS("Demostración lista. Usuarios: demo (administrador) y demo.abogado."))
