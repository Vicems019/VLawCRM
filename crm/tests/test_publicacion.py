from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase
from django.urls import reverse

from crm.management.commands.preparar_publicacion import (
    cerrar_api_publica,
    preparar_plataforma,
)
from crm.models import Despacho, Usuario

from .base import CasoCRM


class PublicacionTests(TestCase):
    def test_una_version_anterior_puede_guardar_en_la_base_nueva(self):
        """Lo que se añade después de la primera versión necesita un valor por defecto en la propia base."""
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' "
                "AND (table_name, column_name) IN (('crm_usoia', 'modelo'), ('crm_expediente', 'resumen_ia_huella'), "
                "('crm_expediente', 'correo_ia'), ('crm_usuario', 'puede_editar_plazos')) AND is_nullable = 'NO' AND column_default IS NULL"
            )
            self.assertEqual(cursor.fetchall(), [])

    def test_ninguna_tabla_queda_abierta_en_la_api_de_supabase(self):
        cerrar_api_publica()
        with connection.cursor() as cursor:
            cursor.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND NOT rowsecurity")
            self.assertEqual(cursor.fetchall(), [])
            cursor.execute("SELECT count(*) FROM pg_policies WHERE schemaname = 'public'")
            self.assertEqual(cursor.fetchone()[0], 0)


class AltaDeDespachos(CasoCRM):
    def test_la_plataforma_crea_despachos_sin_ver_sus_datos(self):
        self.assertRaises(CommandError, preparar_plataforma, "corta")
        preparar_plataforma("una-clave-muy-larga")
        self.client.force_login(Usuario.objects.get(username="plataforma"))
        self.assertEqual(self.client.get(reverse("clientes")).status_code, 403)
        self.client.post("/admin/crm/despacho/add/", {"nombre": "Despacho nuevo"})
        nuevo = Despacho.objects.get(nombre="Despacho nuevo")
        r = self.client.post("/admin/crm/usuario/add/", {
            "username": "socia", "usable_password": "true", "password1": "Clave-larga-77", "password2": "Clave-larga-77",
            "first_name": "Eva", "last_name": "Sol", "despacho": nuevo.pk, "rol": "admin",
        })
        self.assertEqual(r.status_code, 302, r.context and r.context["errors"])
        socia = Usuario.objects.get(username="socia")
        self.assertTrue(socia.es_admin and socia.despacho == nuevo and not socia.is_staff)
        self.client.force_login(socia)
        self.assertNotContains(self.client.get(reverse("clientes")), "Núñez")
        self.assertEqual(self.client.get("/admin/crm/despacho/").status_code, 302)
