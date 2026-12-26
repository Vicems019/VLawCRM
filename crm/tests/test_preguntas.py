from types import SimpleNamespace
from unittest.mock import patch

from django.test import override_settings
from django.urls import reverse

from crm.models import Documento, Pregunta, UsoIA
from crm.services import preguntas

from .base import CasoCRM


@override_settings(ANTHROPIC_API_KEY="de-prueba")
class PreguntarAlExpediente(CasoCRM):
    def setUp(self):
        super().setUp()
        self.contrato = self.documento("Contrato", "El precio será de 18.450 euros,\n  pagaderos en marzo.")
        self.ruta = reverse("expediente_preguntar", args=[self.expediente.pk])
        parche = patch("crm.services.ia._cliente")
        self.api = parche.start().return_value.beta.messages
        self.addCleanup(parche.stop)

    def documento(self, nombre, texto, **extra):
        return Documento.objects.create(
            despacho=self.despacho, cliente=self.cliente, expediente=self.expediente, nombre=nombre, texto=texto,
            extension="txt", tamano=1, **extra,
        )

    def preguntar(self, citas=(), consta=True, texto="¿Cuál es el precio?", respuesta="18.450 euros."):
        self.api.parse.return_value = SimpleNamespace(
            stop_reason="end_turn", usage=SimpleNamespace(input_tokens=1, output_tokens=1),
            parsed_output=preguntas.Respuesta(
                consta=consta, respuesta=respuesta, citas=[{"fuente": f, "frase": t} for f, t in citas]),
        )
        return self.client.post(self.ruta, {"texto": texto}, follow=True)

    def enviado(self):
        return self.api.parse.call_args.kwargs["messages"][0]["content"][0]["text"]

    def test_ensena_la_frase_y_lleva_al_documento(self):
        r = self.preguntar([("D1", "el precio será de 18.450 euros, pagaderos en marzo"), ("D9", "Fuente inventada")])
        self.assertContains(r, "18.450 euros.")
        self.assertNotContains(r, "Fuente inventada")
        self.assertNotContains(r, "no la hemos localizado")
        enlace = f"?doc={self.contrato.pk}&pregunta={Pregunta.objects.get().pk}"
        self.assertContains(r, enlace.replace("&", "&amp;"))
        self.assertContains(self.client.get(self.expediente.get_absolute_url() + enlace), "<mark>El precio será")

    def test_avisa_si_la_frase_no_existe_o_no_hay_ninguna(self):
        self.assertContains(self.preguntar([("D1", "El precio será de 20.000 euros")]), "no la hemos localizado")
        self.assertContains(self.preguntar(texto="¿Otra?"), "no ha indicado de dónde sale")

    def test_no_consta_no_ensena_lo_que_diga_la_ia(self):
        r = self.preguntar(consta=False, respuesta="Quizá unos 5.000 euros")
        self.assertContains(r, "No consta en el expediente")
        self.assertNotContains(r, "Quizá")

    def test_repetirla_no_gasta_salvo_que_cambie_algo(self):
        self.preguntar()
        self.assertContains(self.preguntar(texto="¿cual es el  precio?"), "no se ha gastado otra consulta")
        self.assertEqual((UsoIA.objects.count(), Pregunta.objects.count()), (1, 1))
        self.documento("Anexo", "El precio sube.")
        self.preguntar()
        self.assertEqual(UsoIA.objects.count(), 2)

    def test_encuentra_la_respuesta_al_final_de_un_documento_largo_sin_enviarlo_entero(self):
        relleno = "Cláusula de estilo sin interés para nadie.\n" * 3000
        self.documento("Escritura", f"{relleno}La penalización pactada asciende a 900 euros.\n{relleno}")
        r = self.preguntar(texto="¿Qué penalizaciones se pactaron?")
        self.assertIn("asciende a 900 euros", self.enviado())
        self.assertLess(len(self.enviado()), preguntas.MAX_CARACTERES + 3000)
        self.assertContains(r, "solo se han leído las partes")

    def test_dice_que_escaneos_no_ha_leido(self):
        self.documento("Foto del acta", "")
        self.documento("Escaneo leído", "", analisis={"resumen": "Acta de una junta.", "plazos": []})
        r = self.preguntar(consta=False)
        self.assertContains(r, "No consta en lo que se ha podido leer")
        self.assertContains(r, "Foto del acta.")
        self.assertIn("Acta de una junta.", self.enviado())

    def test_otro_despacho_ni_pregunta_ni_borra(self):
        self.preguntar()
        borrar = reverse("pregunta_borrar", args=[Pregunta.objects.get().pk])
        self.client.force_login(self.intruso)
        self.assertEqual(self.client.post(self.ruta, {"texto": "¿Qué?"}).status_code, 404)
        self.assertEqual(self.client.post(borrar).status_code, 404)
        self.client.force_login(self.abogado)
        self.client.post(borrar)
        self.assertEqual(Pregunta.objects.count(), 0)
