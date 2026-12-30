from types import SimpleNamespace
from unittest.mock import patch

import anthropic
import httpx2 as httpx
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from crm.models import Documento, Plazo, UsoIA
from crm.services import ia, papelera

from .base import CasoCRM

TEXTO = "Se concede a la parte demandada el plazo de VEINTE DÍAS para contestar a la demanda."


class Archivos(CasoCRM):
    def subir(self, nombre="cedula.txt", contenido=TEXTO.encode(), **extra):
        return self.client.post(reverse("documento_subir"), {
            "destino": f"e{self.expediente.pk}", "categoria": "otro",
            "archivos": SimpleUploadedFile(nombre, contenido), **extra,
        }, follow=True)

    def test_subir_buscar_y_abrir(self):
        self.subir()
        d = Documento.objects.get()
        self.assertEqual((d.cliente, d.expediente), (self.cliente, self.expediente))
        self.assertContains(self.client.get(reverse("buscar"), {"q": "veinte dias"}), "cedula")
        r = self.client.get(reverse("documento_abrir", args=[d.pk]))
        self.assertEqual(b"".join(r.streaming_content).decode(), TEXTO)
        self.assertEqual(r["X-Content-Type-Options"], "nosniff")

    def test_rechaza_lo_que_no_es_lo_que_dice(self):
        for nombre, contenido in (("virus.exe", b"MZ"), ("falso.pdf", b"hola"), ("vacio.txt", b""), ("pagina.html", b"<b>")):
            self.subir(nombre, contenido)
        self.assertEqual(Documento.objects.count(), 0)

    @override_settings(MAX_SUBIDA_MB=1)
    def test_rechaza_archivos_grandes(self):
        self.subir("grande.txt", b"a" * (1024 * 1024 + 1))
        self.assertEqual(Documento.objects.count(), 0)

    def test_avisa_si_es_identico(self):
        self.subir()
        self.assertContains(self.subir("copia.txt"), "idéntico")


def respuesta(plazos, motivo="end_turn"):
    analisis = ia.AnalisisDocumento(
        categoria="notificacion", resumen="Traslado para contestar.", organo="Juzgado", autos="1/2026",
        fecha_documento="", personas=[], plazos=plazos,
    )
    return SimpleNamespace(
        parsed_output=analisis, stop_reason=motivo, usage=SimpleNamespace(input_tokens=10, output_tokens=5),
        content=[SimpleNamespace(type="text", text="Resumen del asunto.")],
    )


@override_settings(ANTHROPIC_API_KEY="de-prueba")
class LecturaIA(CasoCRM):
    """La IA se sustituye por respuestas preparadas: estas pruebas no gastan ni necesitan clave."""

    def setUp(self):
        super().setUp()
        self.documento = Documento.objects.create(
            despacho=self.despacho, cliente=self.cliente, expediente=self.expediente, nombre="Cédula",
            archivo=SimpleUploadedFile("c.txt", TEXTO.encode()), extension="txt", tamano=1, huella="h", texto=TEXTO,
        )
        parche = patch("crm.services.ia._cliente")
        self.api = parche.start().return_value.beta.messages
        self.addCleanup(parche.stop)
        self.bueno = ia.PlazoPropuesto(tramite="Contestar", cantidad=20, unidad="habiles", cita="plazo de veinte días")
        self.inventado = ia.PlazoPropuesto(tramite="Recurrir", cantidad=5, unidad="habiles", cita="plazo de cinco días")

    def leer(self):
        return self.client.post(reverse("documento_analizar", args=[self.documento.pk]), follow=True)

    def test_la_ia_propone_y_la_persona_confirma(self):
        self.api.parse.return_value = respuesta([self.bueno, self.inventado])
        self.leer()
        self.documento.refresh_from_db()
        self.assertEqual([p["cita_comprobada"] for p in self.documento.analisis["plazos"]], [True, False])
        self.assertEqual(self.documento.categoria, "notificacion")
        self.assertEqual(Plazo.objects.count(), 0)

        vista = self.client.get(self.documento.get_absolute_url(), {"notificado": "2026-07-23"})
        self.assertContains(vista, "18 de septiembre de 2026")
        ruta = reverse("documento_plazo", args=[self.documento.pk, 0])
        for _ in range(2):  # Pulsar dos veces no lo guarda dos veces.
            self.client.post(ruta, {"notificado": "2026-07-23"})
        plazo = Plazo.objects.get()
        self.assertEqual(str(plazo.vence), "2026-09-18")
        self.assertEqual(plazo.cita, "plazo de veinte días")

    def test_leer_de_nuevo_no_repite_lo_que_ya_esta_en_la_agenda(self):
        self.api.parse.return_value = respuesta([self.bueno, self.inventado])
        self.leer()
        self.client.post(reverse("documento_plazo", args=[self.documento.pk, 0]), {"notificado": "2026-07-23"})
        self.api.parse.return_value = respuesta([self.bueno, self.inventado])
        self.leer()
        self.documento.refresh_from_db()
        self.assertEqual([p["estado"] for p in self.documento.analisis["plazos"]], ["guardado", "propuesto"])
        # Si la misma frase fija dos plazos y solo hay uno guardado, no se calla ninguno.
        self.api.parse.return_value = respuesta([self.bueno, self.bueno.model_copy(update={"tramite": "Personarse"})])
        self.leer()
        self.documento.refresh_from_db()
        self.assertEqual([p["estado"] for p in self.documento.analisis["plazos"]], ["propuesto", "propuesto"])

    def test_la_lectura_no_pisa_lo_que_otra_persona_cambia_mientras(self):
        def otra_persona(**_):
            papelera.eliminar(Documento.objects.get(pk=self.documento.pk))
            return respuesta([])

        self.api.parse.side_effect = otra_persona
        self.leer()
        self.assertIsNotNone(Documento.todos.get(pk=self.documento.pk).eliminado_en)

    def test_parte_de_la_fecha_del_documento_y_pregunta(self):
        self.api.parse.return_value = respuesta([self.bueno])
        self.assertContains(self.leer(), "decide si lo añades a la agenda")
        self.documento.refresh_from_db()
        self.documento.analisis["fecha_documento"] = "2026-07-23"
        self.documento.save()
        vista = self.client.get(self.documento.get_absolute_url())
        self.assertContains(vista, "¿Lo añadimos a la agenda?")
        self.assertContains(vista, "18 de septiembre de 2026")
        self.assertContains(vista, "Hemos puesto la fecha del documento")
        self.client.post(reverse("documento_plazo", args=[self.documento.pk, 0]), {"accion": "descartar"})
        self.assertContains(self.client.get(self.documento.get_absolute_url()), "No se ha añadido a la agenda")
        self.assertEqual(Plazo.objects.count(), 0)

    def test_los_fallos_se_explican_y_no_guardan_nada(self):
        peticion = httpx.Request("POST", "https://ejemplo.test")
        self.api.parse.side_effect = anthropic.AuthenticationError(
            "no", response=httpx.Response(401, request=peticion), body=None
        )
        with self.assertLogs("crm", "ERROR"):
            self.assertContains(self.leer(), "La IA no está disponible")
        self.api.parse.side_effect = None
        self.api.parse.return_value = respuesta([], "refusal")
        self.assertContains(self.leer(), "Revísalo a mano")
        self.documento.refresh_from_db()
        self.assertIsNone(self.documento.analisis)

    @override_settings(IA_LIMITE_DIARIO=1)
    def test_limite_diario(self):
        UsoIA.objects.create(despacho=self.despacho, usuario=self.admin, tarea="resumen", referencia="x")
        self.assertContains(self.leer(), "límite de consultas")
        self.api.parse.assert_not_called()

    def test_resumen_del_expediente(self):
        self.api.create.return_value = respuesta([])
        self.client.post(reverse("expediente_resumir", args=[self.expediente.pk]))
        self.expediente.refresh_from_db()
        self.assertEqual(self.expediente.resumen_ia, "Resumen del asunto.")
        self.assertIn(TEXTO, self.api.create.call_args.kwargs["messages"][0]["content"][0]["text"])

    def test_el_resumen_se_conserva_mientras_nada_cambie(self):
        self.api.create.return_value = respuesta([])
        ruta = reverse("expediente_resumir", args=[self.expediente.pk])
        vista = self.client.post(ruta, follow=True)
        self.assertContains(vista, "Se conserva hasta que cambie algo")
        self.assertNotContains(vista, ruta)  # Sin novedades no se ofrece el botón.
        self.client.post(ruta)
        self.assertEqual(self.api.create.call_count, 1)

        Plazo.objects.create(expediente=self.expediente, titulo="Juicio", vence="2027-01-26")
        self.assertContains(self.client.get(self.expediente.get_absolute_url()), "Actualizar resumen")
        self.client.post(ruta)
        self.assertEqual(self.api.create.call_count, 2)

    def test_un_fallo_imprevisto_no_rompe_la_pagina(self):
        self.api.create.side_effect = TypeError("respuesta rara")
        with self.assertLogs("crm", "ERROR"):
            vista = self.client.post(reverse("expediente_resumir", args=[self.expediente.pk]), follow=True)
        self.assertContains(vista, "La consulta a la IA ha fallado")
        self.assertNotContains(vista, "TypeError")

    @override_settings(ANTHROPIC_API_KEY="")
    def test_sin_clave_todo_lo_demas_funciona(self):
        self.assertContains(self.leer(), "no está activada")
