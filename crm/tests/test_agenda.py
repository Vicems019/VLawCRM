from datetime import date

from crm.models import Documento, Expediente, Plazo
from crm.services import agenda
from crm.services.texto import resaltar

from .base import CasoCRM

LUNES = date(2026, 10, 5)


class Calendario(CasoCRM):
    def plazo(self, vence, titulo="Contestar"):
        return Plazo.objects.create(expediente=self.expediente, titulo=titulo, vence=vence)

    def marcas(self, *fechas):
        calendario = agenda.construir(LUNES, [self.plazo(f) for f in fechas], [], set())
        return calendario["asuntos"][0]["marcas"]

    def test_rotulos_cercanos_no_se_tapan(self):
        primera, segunda, lejana = self.marcas(date(2026, 10, 6), date(2026, 10, 8), date(2026, 10, 20))
        self.assertNotEqual(primera["fila"], segunda["fila"])
        self.assertEqual(primera["fila"], lejana["fila"])

    def test_lo_muy_vencido_queda_en_el_primer_dia(self):
        self.assertEqual(self.marcas(date(2026, 1, 1))[0]["columna"], agenda.PRIMERA_COLUMNA)

    def test_el_rotulo_no_se_sale_por_la_derecha(self):
        marca = self.marcas(date(2026, 11, 15))[0]
        self.assertTrue(marca["a_la_izquierda"])
        self.assertEqual(marca["desde"] + agenda.ANCHO_ETIQUETA - 1, marca["columna"])

    def test_lo_posterior_a_seis_semanas_no_aparece(self):
        calendario = agenda.construir(LUNES, [self.plazo(date(2026, 11, 16))], [], set())
        self.assertEqual(calendario["asuntos"], [])

    def test_aviso_de_navidad(self):
        festivos = {date(2026, 12, 25), date(2027, 1, 1), date(2027, 1, 6)}
        self.assertEqual(
            agenda.aviso(date(2026, 12, 23), festivos), {"hoy_cuenta": True, "vuelta": date(2027, 1, 7)}
        )
        self.assertIsNone(agenda.aviso(LUNES, festivos))


class DocumentoEnElExpediente(CasoCRM):
    def test_resalta_la_cita_y_conserva_el_texto(self):
        texto = "Se concede un plazo de\nDIEZ DÍAS para alegar."
        trozos = resaltar(texto, ["plazo de DIEZ DÍAS"])
        self.assertEqual("".join(t for t, _ in trozos), texto)
        self.assertEqual([t for t, marcado in trozos if marcado], ["plazo de\nDIEZ DÍAS"])

    def test_no_abre_documentos_de_otro_expediente(self):
        otro = Expediente.objects.create(despacho=self.despacho, cliente=self.cliente, titulo="Otro")
        ajeno = Documento.objects.create(
            despacho=self.despacho, cliente=self.cliente, expediente=otro, nombre="Secreto",
            texto="TEXTO AJENO", tamano=1,
        )
        respuesta = self.client.get(f"{self.expediente.get_absolute_url()}?doc={ajeno.pk}")
        self.assertNotContains(respuesta, "TEXTO AJENO")
        self.assertEqual(self.client.get(f"{self.expediente.get_absolute_url()}?doc=abc").status_code, 200)
