import csv
import io
import re
from pathlib import Path

from django.conf import settings
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import translation

from crm.models import Actuacion, Aviso, Plazo, Usuario
from crm.services import ia
from crm.services.importacion import _reconocer_columnas

from .base import CasoCRM

CATALOGOS = Path(settings.BASE_DIR) / "crm" / "locale"


class Idiomas(CasoCRM):
    def en_ingles(self, usuario=None):
        Usuario.objects.filter(pk=(usuario or self.admin).pk).update(idioma="en")

    def test_no_falta_ninguna_traduccion(self):
        for idioma, _nombre in settings.LANGUAGES:
            if idioma == settings.LANGUAGE_CODE:
                continue
            carpeta = CATALOGOS / idioma / "LC_MESSAGES"
            self.assertTrue((carpeta / "django.mo").exists())
            bloques = (carpeta / "django.po").read_text(encoding="utf-8").strip().split("\n\n")[1:]
            for bloque in bloques:
                with self.subTest(idioma=idioma, texto=bloque[:80]):
                    self.assertNotIn("fuzzy", bloque)
                    self.assertNotRegex(bloque, r'msgstr(\[\d\])? ""(?!\n")')
                    origen, traducido = re.split(r"\nmsgstr", bloque, maxsplit=1)
                    datos = [set(re.findall(r"%\(\w+\)s", x)) for x in (origen, traducido)]
                    self.assertEqual(*datos)

    def test_se_elige_en_ajustes_y_solo_cambia_para_uno(self):
        self.assertContains(self.client.get(reverse("panel")), 'lang="es"')
        r = self.client.post(reverse("ajustes"), {"idioma": "en"}, follow=True)
        self.assertContains(r, "Language changed.")
        self.assertContains(self.client.get(reverse("clientes")), "Cases in progress")
        self.client.post(reverse("salir"))
        self.assertContains(self.client.get(reverse("entrar")), "Sign in to your firm")
        self.client.force_login(self.abogado)
        self.assertContains(self.client.get(reverse("clientes")), "Expedientes en curso")

    def test_no_se_acepta_un_idioma_que_no_existe(self):
        self.client.post(reverse("ajustes"), {"idioma": "xx"})
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.idioma, "es")

    def test_sin_elegir_sale_en_espanol(self):
        self.client.logout()
        self.assertContains(self.client.get(reverse("entrar"), headers={"accept-language": "en"}), "Entra en tu despacho")

    @override_settings(CORREO_ACTIVO=True, CORREO_REMITENTE="VLawCRM <avisos@example.com>")
    def test_cada_persona_lee_el_mismo_aviso_en_su_idioma(self):
        Usuario.objects.filter(pk=self.admin.pk).update(idioma="en", email="admin@example.com")
        self.client.force_login(self.abogado)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("expediente_estado", args=[self.expediente.pk]), {"estado": "cerrado"})
        self.assertIn("changed the status to “Closed”", mail.outbox[-1].subject)
        aviso = Aviso.objects.get(usuario=self.admin)
        self.assertIn("ha cambiado el estado a «Cerrado»", aviso.visible)
        ruta = reverse("expediente", args=[self.expediente.pk])
        self.assertContains(self.client.get(ruta), "El expediente pasa a «Cerrado»")
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(ruta), "The case is now “Closed”")
        self.client.post(reverse("expediente_estado", args=[self.expediente.pk]), {"estado": "tramite"})
        self.client.force_login(self.abogado)
        self.assertContains(self.client.get(ruta), "El expediente pasa a «En trámite»")

    def test_lo_que_escribe_la_gente_no_se_traduce(self):
        self.en_ingles()
        Actuacion.objects.create(expediente=self.expediente, autor=self.admin, titulo="Llamada", detalle="100 %(x)s")
        r = self.client.get(reverse("expediente", args=[self.expediente.pk]))
        self.assertContains(r, "Llamada")
        self.assertContains(r, "100 %(x)s")

    def test_cambiar_de_idioma_no_gasta_otra_consulta_de_ia(self):
        Plazo.objects.create(expediente=self.expediente, titulo="Contestar", vence="2027-01-15")
        huella = ia.huella_resumen(self.expediente)
        with translation.override("en"):
            self.assertEqual(ia.huella_resumen(self.expediente), huella)

    def test_lo_exportado_en_ingles_se_puede_importar(self):
        self.en_ingles()
        contenido = self.client.post(reverse("clientes_exportar"), {
            "ficha": [self.cliente.pk], "dato": ["apellidos", "nif", "telefono"], "formato": "csv",
        }).content
        self.assertIn("Phone", contenido.decode("utf-8-sig"))
        self.client.force_login(self.intruso)
        r = self.client.post(reverse("clientes_importar"), {"archivo": SimpleUploadedFile("clients.csv", contenido)}, follow=True)
        self.assertContains(r, "12345678Z")

    def test_la_plantilla_en_ingles_se_reconoce_entera(self):
        self.en_ingles()
        for nombre in ("clientes_plantilla", "expedientes_plantilla"):
            contenido = self.client.get(reverse(nombre)).content.decode("utf-8-sig")
            titulos = next(csv.reader(io.StringIO(contenido), delimiter=";"))
            self.assertEqual(len(_reconocer_columnas(titulos)), len(titulos))
