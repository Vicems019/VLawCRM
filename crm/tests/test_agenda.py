from datetime import date, time, timedelta

from django.utils import timezone

from crm.models import Documento, Expediente, Plazo
from crm.services import agenda
from crm.services.texto import resaltar

from .base import CasoCRM

LUNES = date(2026, 10, 5)


class Calendario(CasoCRM):
    def plazo(self, vence, titulo="Contestar", hora=None):
        return Plazo.objects.create(expediente=self.expediente, titulo=titulo, vence=vence, hora=hora)

    def dia(self, fecha, **opciones):
        calendario = agenda.construir(LUNES, Plazo.objects.all(), [], {}, **opciones)
        return next(d for semana in calendario["semanas"] for d in semana if d["fecha"] == fecha)

    def test_con_diez_plazos_el_dia_no_crece(self):
        for _ in range(10):
            self.plazo(LUNES)
        dia = self.dia(LUNES)
        self.assertEqual((len(dia["marcas"]), dia["ocultas"], dia["total"]), (2, 8, 10))

    def test_con_tres_se_ven_dos_y_se_avisa_del_otro(self):
        for _ in range(3):
            self.plazo(LUNES)
        self.assertEqual((len(self.dia(LUNES)["marcas"]), self.dia(LUNES)["ocultas"]), (2, 1))

    def test_lo_que_tiene_hora_va_primero_y_en_orden(self):
        self.plazo(LUNES, "Sin hora")
        self.plazo(LUNES, "Vista", time(12, 0))
        self.plazo(LUNES, "Juicio", time(9, 30))
        self.assertEqual([m["titulo"] for m in self.dia(LUNES)["marcas"]], ["Juicio", "Vista"])

    def test_lo_vencido_antes_de_las_semanas_visibles_se_avisa(self):
        self.plazo(date(2026, 9, 1))
        self.assertEqual(agenda.construir(LUNES, Plazo.objects.all(), [], {})["atrasados"], 1)

    def test_un_dia_lejano_mueve_el_calendario(self):
        self.assertTrue(self.dia(date(2027, 1, 13), elegido=date(2027, 1, 13))["elegido"])

    def test_al_elegir_un_dia_salen_solo_sus_plazos(self):
        hoy = timezone.localdate()
        self.plazo(hoy, "Escrito de hoy", time(10, 15))
        self.plazo(hoy + timedelta(days=1), "Escrito de mañana")
        vista = self.client.get("/", {"dia": hoy.isoformat()})
        self.assertEqual([p.titulo for p in vista.context["del_dia"]], ["Escrito de hoy"])
        self.assertContains(vista, "10:15")

    def test_una_fecha_mal_escrita_no_rompe_la_portada(self):
        for valor in ("ayer", "2026-02-31", "0001-01-01"):
            self.assertEqual(self.client.get("/", {"dia": valor, "desde": valor}).status_code, 200)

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
