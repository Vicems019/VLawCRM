from datetime import date

from django.test import SimpleTestCase

from crm.services.nif import nif_valido
from crm.services.plazos import MESES, NATURALES, calcular, domingo_de_pascua


class Computo(SimpleTestCase):
    def test_salta_agosto(self):
        # Notificado el jueves 23/07/2026, 20 días hábiles: 6 en julio y 14 en septiembre.
        r = calcular(date(2026, 7, 23), 20)
        self.assertEqual(r.vence, date(2026, 9, 18))
        self.assertEqual(r.gracia, date(2026, 9, 21))

    def test_agosto_cuenta_si_es_urgente_o_administrativo(self):
        self.assertEqual(calcular(date(2026, 7, 31), 5, urgente=True).vence, date(2026, 8, 7))
        r = calcular(date(2026, 7, 31), 5, administrativo=True)
        self.assertEqual(r.vence, date(2026, 8, 7))
        self.assertIsNone(r.gracia)

    def test_navidad(self):
        # Del 24/12 al 6/1 no cuenta: el primer día hábil es el jueves 7 de enero.
        self.assertEqual(calcular(date(2026, 12, 23), 1).vence, date(2027, 1, 7))
        self.assertEqual(calcular(date(2026, 12, 23), 1, urgente=True).vence, date(2026, 12, 24))

    def test_pascua_y_viernes_santo(self):
        self.assertEqual(domingo_de_pascua(2025), date(2025, 4, 20))
        self.assertEqual(domingo_de_pascua(2026), date(2026, 4, 5))
        self.assertEqual(domingo_de_pascua(2027), date(2027, 3, 28))
        self.assertEqual(calcular(date(2026, 4, 2), 1).vence, date(2026, 4, 6))

    def test_festivo_del_despacho(self):
        festivos = {date(2026, 4, 6): "Fiesta local"}
        self.assertEqual(calcular(date(2026, 4, 2), 1, festivos=festivos).vence, date(2026, 4, 7))

    def test_meses_de_fecha_a_fecha(self):
        # 31 de enero + 1 mes = 28 de febrero, sábado y víspera de domingo.
        r = calcular(date(2026, 1, 31), 1, MESES)
        self.assertEqual(r.vence, date(2026, 3, 2))
        self.assertTrue(r.prorrogado)
        self.assertEqual(calcular(date(2026, 1, 15), 1, MESES).vence, date(2026, 2, 16))

    def test_naturales_prorroga_si_acaba_en_inhabil(self):
        self.assertEqual(calcular(date(2026, 3, 2), 5, NATURALES).vence, date(2026, 3, 9))

    def test_cantidades_no_validas(self):
        for cantidad in (0, -1, 366):
            with self.assertRaises(ValueError):
                calcular(date(2026, 1, 15), cantidad)


class Nif(SimpleTestCase):
    def test_validos_y_no_validos(self):
        for nif in ("12345678Z", "X1234567L", "A58818501"):
            self.assertTrue(nif_valido(nif), nif)
        for nif in ("12345678A", "X1234567A", "A58818502", "1234", ""):
            self.assertFalse(nif_valido(nif), nif)
