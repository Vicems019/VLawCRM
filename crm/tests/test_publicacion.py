from django.db import connection
from django.test import TestCase

from crm.management.commands.preparar_publicacion import cerrar_api_publica


class PublicacionTests(TestCase):
    def test_una_version_anterior_puede_guardar_en_la_base_nueva(self):
        """Lo que se añade después de la primera versión necesita un valor por defecto en la propia base."""
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' "
                "AND (table_name, column_name) IN (('crm_usoia', 'modelo'), ('crm_expediente', 'resumen_ia_huella'), "
                "('crm_expediente', 'correo_ia')) AND is_nullable = 'NO' AND column_default IS NULL"
            )
            self.assertEqual(cursor.fetchall(), [])

    def test_ninguna_tabla_queda_abierta_en_la_api_de_supabase(self):
        cerrar_api_publica()
        with connection.cursor() as cursor:
            cursor.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND NOT rowsecurity")
            self.assertEqual(cursor.fetchall(), [])
            cursor.execute("SELECT count(*) FROM pg_policies WHERE schemaname = 'public'")
            self.assertEqual(cursor.fetchone()[0], 0)
