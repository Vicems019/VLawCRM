import smtplib
from datetime import timedelta
from unittest import mock

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from crm.models import Aviso, Documento, Expediente, Plazo

from .base import CasoCRM

ANALISIS = {"plazos": [{"tramite": "Alegar", "cantidad": 10, "unidad": "habiles", "cita": "x", "estado": "propuesto"}]}


@override_settings(CORREO_ACTIVO=True, CORREO_REMITENTE="VLawCRM <avisos@example.com>")
class Avisos(CasoCRM):
    def setUp(self):
        super().setUp()
        self.expediente.responsable = self.abogado
        self.expediente.save()
        type(self.abogado).objects.filter(pk=self.abogado.pk).update(email="abogado@example.com")

    def parar(self, dias=10):
        antes = timezone.now() - timedelta(days=dias)
        Expediente.objects.filter(pk=self.expediente.pk).update(actualizado=antes)
        Plazo.objects.update(creado=antes)

    def plazo(self, dias):
        return Plazo.objects.create(
            expediente=self.expediente, titulo="Llamar a José", vence=timezone.localdate() + timedelta(days=dias)
        )

    def asignar(self, a):
        return self.client.post(reverse("expediente_editar", args=[self.expediente.pk]), {
            "titulo": self.expediente.titulo, "cliente": self.cliente.pk, "jurisdiccion": "civil",
            "estado": "abierto", "fecha_apertura": "2026-12-01", "responsable": a.pk if a else "",
        })

    def anotar(self):
        self.client.post(self.expediente.get_absolute_url(), {"tipo": "nota", "titulo": "Hola", "fecha": "2026-12-01"})

    def test_solo_se_avisa_al_responsable_y_no_de_lo_suyo(self):
        self.anotar()
        self.assertEqual([a.usuario for a in Aviso.objects.all()], [self.abogado])
        self.client.force_login(self.abogado)
        self.anotar()
        self.assertEqual(Aviso.objects.count(), 1)
        self.asignar(None)
        Aviso.objects.all().delete()
        self.anotar()
        self.assertEqual(Aviso.objects.count(), 0)

    def test_asignar_avisa_por_los_dos_medios_sin_datos_del_cliente(self):
        self.asignar(None)
        Aviso.objects.all().delete()
        with self.captureOnCommitCallbacks(execute=True):
            self.asignar(self.abogado)
        self.assertEqual(Aviso.objects.filter(tipo="asignado", usuario=self.abogado).count(), 1)
        self.assertEqual([m.to for m in mail.outbox], [["abogado@example.com"]])
        self.assertIn(self.expediente.numero, mail.outbox[0].subject)
        self.assertNotIn("Núñez", mail.outbox[0].body)
        self.assertNotIn(self.expediente.titulo, mail.outbox[0].body)

    def test_documentos_y_plazos_llegan_por_correo_solo_al_responsable(self):
        acciones = [
            ("documento_subir", {"destino": f"e{self.expediente.pk}", "categoria": "otro",
                                 "archivos": SimpleUploadedFile("a.txt", b"hola")}, "ha añadido un documento"),
            ("plazo_crear", {"titulo": "Contestar", "expediente": self.expediente.pk, "vence": "2027-03-01"}, "un plazo"),
        ]
        for ruta, datos, texto in acciones:
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(reverse(ruta), datos)
            enviado = mail.outbox.pop()
            self.assertEqual((enviado.to, mail.outbox), (["abogado@example.com"], []))
            self.assertIn(texto, enviado.subject)
            self.assertIn(self.expediente.numero, enviado.subject)
            self.assertNotIn("Contestar", enviado.body)

    def test_cada_cambio_de_otra_persona_llega_por_correo_sin_datos_del_cliente(self):
        documento = Documento.objects.create(
            despacho=self.despacho, cliente=self.cliente, expediente=self.expediente, nombre="Auto secreto",
            tamano=1, extension="txt", texto="hola",
        )
        plazo = self.plazo(5)
        ficha = {"nombre": "José", "apellidos": "Núñez Gil", "nif": "12345678Z", "tipo": "persona", "estado": "activo"}
        datos = {"titulo": "Otro asunto secreto", "cliente": self.cliente.pk, "jurisdiccion": "civil", "estado": "abierto",
                 "fecha_apertura": str(self.expediente.fecha_apertura), "responsable": self.abogado.pk}
        self.anotar()
        nota = self.expediente.actuaciones.first()
        mail.outbox.clear()
        Aviso.objects.all().delete()
        acciones = [
            ("expediente", self.expediente.pk, {"tipo": "nota", "titulo": "Secreto", "fecha": "2026-12-01"}, "una anotación"),
            ("actuacion_borrar", nota.pk, {}, "ha borrado una anotación"),
            ("expediente_estado", self.expediente.pk, {"estado": "tramite"}, "el estado a «En trámite»"),
            ("expediente_editar", self.expediente.pk, datos, "título del asunto"),
            ("cliente_editar", self.cliente.pk, {**ficha, "telefono": "600999888"}, "teléfono"),
            ("documento", documento.pk, {"nombre": "Secreto 2", "categoria": "otro", "expediente": self.expediente.pk}, "la ficha"),
            ("plazo_cambiar", plazo.pk, {"accion": "borrar"}, "ha borrado un plazo"),
            ("documento_eliminar", documento.pk, {}, "un documento a la papelera"),
            ("recuperar", ("documento", documento.pk), {}, "ha recuperado un documento"),
            ("expediente_eliminar", self.expediente.pk, {}, "a la papelera el expediente"),
            ("recuperar", ("expediente", self.expediente.pk), {}, "ha recuperado de la papelera"),
            ("cliente_eliminar", self.cliente.pk, {}, "a la papelera el expediente"),
        ]
        for ruta, clave, envio, texto in acciones:
            with self.subTest(ruta=ruta, texto=texto):
                with self.captureOnCommitCallbacks(execute=True):
                    self.client.post(reverse(ruta, args=clave if isinstance(clave, tuple) else [clave]), envio)
                self.assertEqual([m.to for m in mail.outbox], [["abogado@example.com"]])
                enviado = mail.outbox.pop()
                self.assertIn(texto, enviado.subject)
                self.assertIn(self.expediente.numero, enviado.subject)
                for privado in ("ecreto", "Núñez", "José", "600999888"):
                    self.assertNotIn(privado, enviado.subject + enviado.body)

    def test_mis_propios_cambios_no_me_llegan(self):
        self.client.force_login(self.abogado)
        with self.captureOnCommitCallbacks(execute=True):
            self.anotar()
            self.client.post(reverse("expediente_estado", args=[self.expediente.pk]), {"estado": "tramite"})
        self.assertEqual((Aviso.objects.count(), mail.outbox), (0, []))

    def test_un_fallo_del_correo_no_impide_asignar_y_se_repite(self):
        self.asignar(None)
        with mock.patch("crm.services.correo.EmailMessage.send", side_effect=OSError), self.assertLogs("crm", "ERROR"):
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.asignar(self.abogado).status_code, 302)
        self.client.get(reverse("tarea_diaria"))
        self.client.get(reverse("tarea_diaria"))
        self.assertEqual(len(mail.outbox), 1)

    def test_la_tarea_diaria_avisa_una_sola_vez_de_lo_parado(self):
        self.plazo(2)
        self.client.get(reverse("tarea_diaria"))
        self.assertEqual(Aviso.objects.count(), 0, "Con movimiento reciente no se avisa")
        self.parar()
        self.client.logout()
        for _ in range(2):
            self.assertEqual(self.client.get(reverse("tarea_diaria")).json(), {"estado": "ok"})
        self.assertEqual((Aviso.objects.filter(tipo="vence").count(), len(mail.outbox)), (1, 1))
        self.assertNotIn("José", mail.outbox[0].body)

    def test_la_vispera_se_avisa_aunque_haya_movimiento(self):
        self.plazo(1)
        self.plazo(8)
        self.client.get(reverse("tarea_diaria"))
        self.assertEqual(Aviso.objects.count(), 1)

    def test_no_se_avisa_de_lo_hecho_lo_cerrado_ni_la_papelera(self):
        hecho = self.plazo(0)
        Plazo.objects.filter(pk=hecho.pk).update(cumplido_en=timezone.now())
        self.client.get(reverse("tarea_diaria"))
        self.plazo(0)
        Expediente.objects.update(estado="cerrado")
        self.client.get(reverse("tarea_diaria"))
        Expediente.objects.update(estado="abierto", eliminado_en=timezone.now())
        self.client.get(reverse("tarea_diaria"))
        self.assertEqual(Aviso.objects.count(), 0)

    def test_nadie_abre_avisos_de_otro(self):
        self.anotar()
        aviso = Aviso.objects.get()
        self.assertEqual(self.client.get(reverse("aviso", args=[aviso.pk])).status_code, 404)
        self.client.force_login(self.abogado)
        self.assertRedirects(self.client.get(reverse("aviso", args=[aviso.pk])), self.expediente.get_absolute_url())
        aviso.refresh_from_db()
        self.assertIsNotNone(aviso.leido_en)

    def test_la_campanita_cuenta_los_plazos_sin_confirmar_de_cada_uno(self):
        Documento.objects.create(
            despacho=self.despacho, cliente=self.cliente, expediente=self.expediente, nombre="Auto",
            tamano=1, extension="txt", analisis=ANALISIS,
        )
        self.assertEqual(self.client.get("/").context["avisos_por_confirmar"], 0)
        self.client.force_login(self.abogado)
        self.assertEqual(self.client.get("/").context["avisos_por_confirmar"], 1)
        self.assertContains(self.client.get(reverse("avisos"), {"corto": ""}), "Plazo sin confirmar en «Auto»")

    def test_la_papelera_avisa_y_oculta_los_avisos_del_expediente(self):
        self.anotar()
        self.client.post(reverse("expediente_eliminar", args=[self.expediente.pk]))
        self.client.force_login(self.abogado)
        avisos = self.client.get(reverse("avisos")).context["pagina"].object_list
        self.assertEqual(len(avisos), 1)
        self.assertIn("papelera", avisos[0].texto)


class AgendaPorPersona(CasoCRM):
    def setUp(self):
        super().setUp()
        hoy = timezone.localdate()
        for persona, titulo in ((self.admin, "Mío"), (self.abogado, "Suyo"), (None, "De nadie")):
            expediente = Expediente.objects.create(
                despacho=self.despacho, cliente=self.cliente, titulo="Asunto", responsable=persona
            )
            Plazo.objects.create(expediente=expediente, titulo=titulo, vence=hoy)

    def titulos(self, ruta, **filtro):
        contexto = self.client.get(ruta, filtro).context
        return {p.titulo for p in (contexto["siguientes"] if ruta == "/" else contexto["pagina"])}

    def test_por_defecto_lo_mio_y_se_puede_elegir(self):
        for ruta in ("/", "/plazos/"):
            self.assertEqual(self.titulos(ruta), {"Mío"})
            self.assertEqual(self.titulos(ruta, de="todos"), {"Mío", "Suyo", "De nadie"})
            self.assertEqual(self.titulos(ruta, de=self.abogado.pk), {"Suyo"})
            self.assertEqual(self.titulos(ruta, de="nadie"), {"De nadie"})
            self.assertEqual(self.titulos(ruta, de=self.intruso.pk), {"Mío"}, "No se elige a nadie de otro despacho")

    def test_avisa_de_lo_que_no_lleva_nadie(self):
        self.assertEqual(self.client.get("/").context["sin_responsable"], 1)
        self.abogado.is_active = False
        self.abogado.save()
        self.assertEqual(self.client.get("/").context["sin_responsable"], 2)


@override_settings(CORREO_ACTIVO=True, CORREO_REMITENTE="VLawCRM <avisos@example.com>")
class CorreoDePrueba(CasoCRM):
    def test_correo_de_prueba(self):
        self.client.force_login(self.abogado)
        datos = {"email": "nueva@example.com", "probar": ""}
        self.assertContains(self.client.post(reverse("ajustes"), datos, follow=True), "enviado a nueva@example.com")
        self.assertEqual([m.to for m in mail.outbox], [["nueva@example.com"]])
        self.assertContains(self.client.post(reverse("ajustes"), datos, follow=True), "Espera un minuto")
        self.assertEqual(len(mail.outbox), 1)

    def test_correo_de_prueba_explica_el_fallo(self):
        self.client.force_login(self.abogado)
        fallo = smtplib.SMTPAuthenticationError(535, b"no")
        with mock.patch("crm.services.correo.EmailMessage.send", side_effect=fallo), self.assertLogs("crm", "ERROR"):
            respuesta = self.client.post(reverse("ajustes"), {"email": "a@example.com", "probar": ""}, follow=True)
        self.assertContains(respuesta, "no está bien configurado")
