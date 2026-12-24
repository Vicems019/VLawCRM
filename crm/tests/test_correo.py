from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from django.test import override_settings
from django.urls import reverse

from crm.models import Actuacion, Documento, Plazo
from crm.services import ia

from .base import CasoCRM


@override_settings(ANTHROPIC_API_KEY="de-prueba")
class CorreoAlCliente(CasoCRM):
    def setUp(self):
        super().setUp()
        self.expediente.descripcion = "ESTRATEGIA INTERNA"
        self.expediente.save()
        Plazo.objects.create(expediente=self.expediente, titulo="Juicio", vence=date(2027, 1, 26))
        self.ruta = reverse("expediente_correo", args=[self.expediente.pk])
        parche = patch("crm.services.ia._cliente")
        self.api = parche.start().return_value.beta.messages
        self.addCleanup(parche.stop)

    def redactar(self, cuerpo, **datos):
        self.api.parse.return_value = SimpleNamespace(
            stop_reason="end_turn", usage=SimpleNamespace(input_tokens=1, output_tokens=1),
            parsed_output=ia.CorreoCliente(asunto="Novedades", cuerpo=cuerpo),
        )
        return self.client.post(self.ruta, {"accion": "redactar", **datos}, follow=True)

    def test_solo_se_envia_lo_necesario(self):
        self.redactar("Hola", encargo="Pide la nómina")
        enviado = self.api.parse.call_args.kwargs["messages"][0]["content"][0]["text"]
        self.assertIn("26 de enero de 2027", enviado)
        self.assertIn("<encargo>Pide la nómina</encargo>", enviado)
        for privado in ("ESTRATEGIA INTERNA", self.cliente.nif, self.cliente.telefono):
            self.assertNotIn(privado, enviado)

    def test_avisa_de_fechas_que_no_constan(self):
        self.assertNotContains(self.redactar("El juicio es el 26 de enero."), "No aparece entre los datos")
        self.assertContains(self.redactar("El juicio es el 27 de enero."), "Comprueba 27 de enero")

    def test_no_se_anota_con_datos_pendientes(self):
        self.redactar("Llame al [REVISAR]")
        self.client.post(self.ruta, {"accion": "anotar", "asunto": "A", "cuerpo": "Llame al [REVISAR]"})
        self.assertEqual(Actuacion.objects.count(), 0)
        self.client.post(self.ruta, {"accion": "anotar", "asunto": "A", "cuerpo": "Llame al despacho"})
        self.assertEqual(Actuacion.objects.get().detalle, "Llame al despacho")
        self.expediente.refresh_from_db()
        self.assertIsNone(self.expediente.correo_ia)

    def test_otro_despacho_no_entra(self):
        self.client.force_login(self.intruso)
        self.assertEqual(self.client.get(self.ruta).status_code, 404)


class DatosDelResumen(CasoCRM):
    def test_un_documento_leido_no_se_reenvia_entero(self):
        comun = {"despacho": self.despacho, "cliente": self.cliente, "expediente": self.expediente, "tamano": 1}
        Documento.objects.create(
            nombre="Leído", texto="LARGO " * 5000, **comun,
            analisis={"resumen": "Admite la demanda.", "plazos": [{"cita": "veinte días", "estado": "propuesto"}]},
        )
        Documento.objects.create(nombre="Sin leer", texto="x" * 9000, **comun)
        datos = ia.datos_resumen(self.expediente)
        self.assertIn("Admite la demanda.", datos)
        self.assertIn("veinte días", datos)
        self.assertNotIn("LARGO", datos)
        self.assertLess(len(datos), ia.MAX_POR_DOCUMENTO + 1000)
