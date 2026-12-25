"""Datos mínimos para las pruebas: dos despachos que nunca deben mezclarse."""

import shutil
import tempfile

from django.test import TestCase, override_settings

from crm.models import Cliente, Despacho, Expediente, Usuario

CARPETA = tempfile.mkdtemp(prefix="crm-pruebas-")


@override_settings(MEDIA_ROOT=CARPETA, ANTHROPIC_API_KEY="")
class CasoCRM(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.despacho = Despacho.objects.create(nombre="Uno")
        cls.ajeno = Despacho.objects.create(nombre="Dos")
        cls.admin = Usuario.objects.create_user("admin1", password="x", despacho=cls.despacho, rol="admin")
        cls.abogado = Usuario.objects.create_user("abogado1", password="x", despacho=cls.despacho, rol="abogado")
        cls.intruso = Usuario.objects.create_user("intruso", password="x", despacho=cls.ajeno, rol="admin")
        cls.cliente = Cliente.objects.create(
            despacho=cls.despacho, nombre="José", apellidos="Núñez Gil", nif="12345678Z", telefono="600111222"
        )
        cls.expediente = Expediente.objects.create(
            despacho=cls.despacho, cliente=cls.cliente, titulo="Reclamación de cantidad", responsable=cls.admin,
        )

    def setUp(self):
        self.client.force_login(self.admin)

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(CARPETA, ignore_errors=True)
