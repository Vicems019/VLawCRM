import json
from datetime import timedelta
from unittest import mock

from altcha import Challenge, Payload, solve_challenge
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from crm.models import Despacho, IntentosAcceso, Usuario
from crm.services import acceso


class Intentos(TestCase):
    @classmethod
    def setUpTestData(cls):
        despacho = Despacho.objects.create(nombre="Uno")
        Usuario.objects.create_user("ana", password="buena", despacho=despacho)

    def setUp(self):
        for nombre, valor in (("COSTE", 1), ("VUELTAS", 5)):
            parche = mock.patch.object(acceso, nombre, valor)
            parche.start()
            self.addCleanup(parche.stop)

    def entrar(self, clave, usuario="ana", **extra):
        return self.client.post(reverse("entrar"), {"username": usuario, "password": clave, **extra})

    def resolver(self, respuesta):
        reto = Challenge.from_dict(json.loads(respuesta.context["captcha"]))
        return Payload(reto, solve_challenge(reto)).to_base64()

    def bloquear(self):
        for _ in range(3):
            respuesta = self.entrar("mala")
        return respuesta

    def test_al_tercer_fallo_no_entra_ni_con_la_buena(self):
        self.assertContains(self.entrar("mala"), "Te quedan 2 intentos")
        self.assertContains(self.entrar("mala"), "Te queda 1 intento.")
        self.assertContains(self.entrar("mala"), "No soy un robot")
        self.assertEqual(self.entrar("buena").status_code, 200)
        self.assertEqual(self.entrar("buena", usuario=" ANA ").status_code, 200, "Mayúsculas y espacios no lo evitan")

    def test_pasadas_tres_horas_se_puede_volver_a_intentar(self):
        self.bloquear()
        IntentosAcceso.objects.update(ultimo=timezone.now() - timedelta(hours=2, minutes=59))
        self.assertEqual(self.entrar("buena").status_code, 200)
        IntentosAcceso.objects.update(ultimo=timezone.now() - timedelta(hours=3))
        self.assertContains(self.entrar("mala"), "Te quedan 2 intentos")
        self.assertEqual(self.entrar("buena").status_code, 302)
        self.assertEqual(IntentosAcceso.objects.count(), 0)

    def test_el_captcha_vale_para_un_solo_intento(self):
        solucion = self.resolver(self.bloquear())
        self.assertContains(self.entrar("mala", altcha=solucion), "no son correctos")
        repetida = self.entrar("buena", altcha=solucion)
        self.assertContains(repetida, "Márcala otra vez")
        self.assertEqual(self.entrar("buena", altcha=self.resolver(repetida)).status_code, 302)

    def test_no_sirve_un_captcha_de_otro_usuario_ni_inventado(self):
        self.bloquear()
        for _ in range(3):
            otra = self.entrar("mala", usuario="otra")
        for respuesta in (self.resolver(otra), "e30=", "%%%", "x" * 6000, ""):
            self.assertEqual(self.entrar("buena", altcha=respuesta).status_code, 200)

    def test_el_panel_tecnico_no_evita_el_limite(self):
        respuesta = self.client.post("/admin/login/", {"username": "ana", "password": "buena"})
        self.assertRedirects(respuesta, "/entrar/?next=%2Fadmin%2F")
        self.entrar("buena")
        self.assertEqual(self.client.get("/admin/login/").status_code, 403)
