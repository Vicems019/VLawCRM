from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from django.core import mail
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

    def redactar(self, respuesta, **escrito):
        self.api.parse.return_value = SimpleNamespace(
            stop_reason="end_turn", usage=SimpleNamespace(input_tokens=1, output_tokens=1),
            parsed_output=ia.CorreoCliente(asunto="Novedades", cuerpo=respuesta),
        )
        return self.client.post(self.ruta, {"accion": "redactar", "asunto": "", "cuerpo": "", **escrito}, follow=True)

    def test_solo_se_envia_lo_necesario(self):
        self.redactar("Hola", asunto="Nómina", cuerpo="Pide la nómina")
        enviado = self.api.parse.call_args.kwargs["messages"][0]["content"][0]["text"]
        self.assertIn("26 de enero de 2027", enviado)
        self.assertIn("Asunto: Nómina\nPide la nómina\n</escrito_por_el_abogado>", enviado)
        for privado in ("ESTRATEGIA INTERNA", self.cliente.nif, self.cliente.telefono):
            self.assertNotIn(privado, enviado)

    def test_avisa_de_fechas_que_no_constan(self):
        self.assertNotContains(self.redactar("El juicio es el 26 de enero."), "No aparece entre los datos")
        self.assertContains(self.redactar("El juicio es el 27 de enero."), "Comprueba 27 de enero")

    def test_lo_escrito_a_mano_no_se_pierde_y_se_puede_recuperar(self):
        self.redactar("Texto de la IA", asunto="Mío", cuerpo="Mi nota")
        self.assertContains(self.client.get(self.ruta), "Texto de la IA")
        self.client.post(self.ruta, {"accion": "recuperar"})
        self.assertContains(self.client.get(self.ruta), "Mi nota")
        self.api.parse.side_effect = ia.ErrorIA("No disponible")
        self.client.post(self.ruta, {"accion": "redactar", "asunto": "", "cuerpo": "Otra nota"})
        self.assertContains(self.client.get(self.ruta), "Otra nota")

    def test_otro_despacho_no_entra(self):
        self.client.force_login(self.intruso)
        self.assertEqual(self.client.get(self.ruta).status_code, 404)


@override_settings(CORREO_ACTIVO=True, CORREO_REMITENTE="VLawCRM <app@despacho.es>")
class EnvioAlCliente(CasoCRM):
    def setUp(self):
        super().setUp()
        self.ruta = reverse("expediente_correo", args=[self.expediente.pk])
        self.cliente.email = "jose@cliente.es"
        self.cliente.save()
        self.admin.email = "lucia@despacho.es"
        self.admin.save()

    def enviar(self, cuerpo="Hola", asunto="Novedades"):
        return self.client.post(self.ruta, {"accion": "enviar", "asunto": asunto, "cuerpo": cuerpo}, follow=True)

    def test_se_envia_al_cliente_y_queda_anotado(self):
        self.assertContains(self.enviar(asunto="Novedades\r\nBcc: x@x.es"), "Correo enviado a jose@cliente.es")
        mensaje = mail.outbox[0]
        self.assertEqual((mensaje.to, mensaje.reply_to), (["jose@cliente.es"], ["lucia@despacho.es"]))
        self.assertIn("<app@despacho.es>", mensaje.from_email)
        self.assertEqual(mensaje.subject, "Novedades Bcc: x@x.es")
        self.assertIn("Hola", Actuacion.objects.get().detalle)
        self.expediente.refresh_from_db()
        self.assertIsNone(self.expediente.correo_ia)

    def test_no_se_envia_si_algo_falta(self):
        self.assertContains(self.enviar("Llame al [REVISAR]"), "completa o quita")
        self.enviar("")
        self.cliente.email = "jose@example.com"
        self.cliente.save()
        self.assertContains(self.enviar(), "dirección inventada")
        self.cliente.email = ""
        self.cliente.save()
        self.assertContains(self.enviar(), "no tiene correo en su ficha")
        self.assertEqual((mail.outbox, Actuacion.objects.count()), ([], 0))
        self.expediente.refresh_from_db()
        self.assertEqual(self.expediente.correo_ia["cuerpo"], "Hola", "El borrador se conserva")

    def test_limite_diario(self):
        with patch("crm.services.correo.ENVIOS_DIARIOS", 1):
            self.enviar()
            self.assertContains(self.enviar(), "límite de 1 correos")
        self.assertEqual(len(mail.outbox), 1)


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
