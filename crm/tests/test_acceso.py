from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from crm.models import Actuacion, Cliente, Documento, Expediente, Plazo
from crm.services import demo, papelera
from crm.services.archivos import crear_documento

from .base import CasoCRM


class Permisos(CasoCRM):
    def setUp(self):
        super().setUp()
        self.documento, _ = crear_documento(
            archivo=SimpleUploadedFile("carta.txt", b"Contenido secreto"), cliente=self.cliente,
            expediente=self.expediente, usuario=self.admin,
        )
        self.plazo = Plazo.objects.create(expediente=self.expediente, titulo="Contestar", vence="2026-12-30")
        self.actuacion = Actuacion.objects.create(expediente=self.expediente, titulo="Llamada", tipo="llamada")

    def test_sin_sesion_pide_entrar(self):
        self.client.logout()
        for nombre in ("panel", "clientes", "expedientes", "documentos", "plazos", "clientes_importar", "expedientes_importar", "expedientes_exportar", "ajustes"):
            r = self.client.get(reverse(nombre))
            self.assertEqual(r.status_code, 302, nombre)
            self.assertIn("/entrar/", r.url)
        self.assertEqual(self.client.get(reverse("documento_abrir", args=[self.documento.pk])).status_code, 302)

    def test_otro_despacho_no_ve_ni_toca_nada(self):
        self.client.force_login(self.intruso)
        lecturas = [
            ("cliente", self.cliente.pk), ("cliente_editar", self.cliente.pk), ("expediente", self.expediente.pk),
            ("expediente_editar", self.expediente.pk), ("documento", self.documento.pk),
            ("documento_abrir", self.documento.pk), ("plazo_editar", self.plazo.pk),
            ("expediente_correo", self.expediente.pk),
        ]
        for nombre, pk in lecturas:
            self.assertEqual(self.client.get(reverse(nombre, args=[pk])).status_code, 404, nombre)
        escrituras = [
            ("cliente_eliminar", self.cliente.pk), ("expediente_estado", self.expediente.pk),
            ("expediente_resumir", self.expediente.pk), ("expediente_eliminar", self.expediente.pk),
            ("documento_analizar", self.documento.pk), ("documento_eliminar", self.documento.pk),
            ("plazo_cambiar", self.plazo.pk), ("actuacion_borrar", self.actuacion.pk),
            ("usuario_cambiar", self.abogado.pk), ("plazo_editar", self.plazo.pk),
        ]
        for nombre, pk in escrituras:
            self.assertEqual(self.client.post(reverse(nombre, args=[pk])).status_code, 404, nombre)
        for nombre in ("panel", "clientes", "expedientes", "documentos", "plazos"):
            self.assertNotContains(self.client.get(reverse(nombre)), "Núñez")
        self.assertNotContains(self.client.get(reverse("buscar"), {"q": "secreto"}), "carta")
        # Tampoco las personas del otro despacho ni su agenda, aunque se pida a mano.
        for nombre in ("usuarios", "panel", "plazos", "clientes_exportar"):
            self.assertNotContains(self.client.get(reverse(nombre), {"de": self.admin.pk}), self.admin.username)
        for nombre in ("panel", "plazos"):
            self.assertNotContains(self.client.get(reverse(nombre), {"de": self.admin.pk}), "Contestar")

    def test_no_se_cuela_un_id_ajeno_en_un_formulario(self):
        self.client.force_login(self.intruso)
        self.client.post(reverse("expediente_nuevo"), {
            "titulo": "Robo", "cliente": self.cliente.pk, "jurisdiccion": "civil", "estado": "abierto",
            "fecha_apertura": "2026-12-01",
        })
        self.client.post(reverse("plazo_crear"), {"titulo": "X", "expediente": self.expediente.pk, "vence": "2026-12-30"})
        self.client.post(reverse("documento_subir"), {
            "destino": f"e{self.expediente.pk}", "categoria": "otro", "archivos": SimpleUploadedFile("a.txt", b"hola"),
        })
        self.assertEqual((Expediente.objects.count(), Plazo.objects.count(), Documento.objects.count()), (1, 1, 1))

    def test_abogado_no_entra_en_administracion(self):
        self.client.force_login(self.abogado)
        for nombre in (
            "clientes_importar", "clientes_plantilla", "clientes_exportar", "expedientes_importar", "expedientes_plantilla",
            "expedientes_exportar", "usuarios", "papelera",
        ):
            self.assertEqual(self.client.get(reverse(nombre)).status_code, 403, nombre)
        for nombre in ("festivos", "restaurar_demo"):
            self.assertEqual(self.client.post(reverse(nombre)).status_code, 403, nombre)
        self.assertEqual(self.client.get(reverse("expediente", args=[self.expediente.pk])).status_code, 200)

    def test_paginas_de_error_y_entrada_llevan_el_nombre(self):
        self.assertContains(self.client.get("/no-existe/"), settings.NOMBRE_APP, status_code=404)
        self.client.logout()
        self.assertContains(self.client.get(reverse("entrar")), settings.NOMBRE_APP)

    def test_usuario_sin_acceso_pierde_la_sesion(self):
        self.client.force_login(self.abogado)
        self.abogado.is_active = False
        self.abogado.save()
        self.assertEqual(self.client.get(reverse("panel")).status_code, 302)


class Fichas(CasoCRM):
    def test_alta_edicion_y_busqueda_sin_tildes(self):
        self.client.post(reverse("cliente_nuevo"), {"nombre": "Begoña", "apellidos": "Ávila", "tipo": "persona", "estado": "activo"})
        nuevo = Cliente.objects.get(nombre="Begoña")
        self.client.post(reverse("cliente_editar", args=[nuevo.pk]), {
            "nombre": "Begoña", "apellidos": "Ávila", "tipo": "persona", "estado": "activo", "telefono": "655 12 34 56",
        })
        self.assertContains(self.client.get(reverse("clientes"), {"q": "begona avila"}), "Begoña")
        self.assertContains(self.client.get(reverse("clientes"), {"q": "655 12 34"}), "Begoña")
        self.assertNotContains(self.client.get(reverse("clientes"), {"q": "begona"}), "Núñez")

    def test_nif_repetido_o_incorrecto_no_se_guarda(self):
        for nif in ("12345678Z", "12345678A"):
            r = self.client.post(reverse("cliente_nuevo"), {"nombre": "Otro", "tipo": "persona", "estado": "activo", "nif": nif})
            self.assertEqual(r.status_code, 200)
        self.assertEqual(Cliente.objects.count(), 1)

    def test_numeros_correlativos(self):
        otro = Expediente.objects.create(despacho=self.despacho, cliente=self.cliente, titulo="Dos")
        self.assertEqual(int(otro.numero[-4:]), int(self.expediente.numero[-4:]) + 1)

    def test_papelera_recupera_solo_lo_eliminado_a_la_vez(self):
        antes = Expediente.objects.create(despacho=self.despacho, cliente=self.cliente, titulo="Eliminado antes")
        self.client.post(reverse("expediente_eliminar", args=[antes.pk]))
        self.client.post(reverse("cliente_eliminar", args=[self.cliente.pk]))
        self.assertEqual((Cliente.objects.count(), Expediente.objects.count()), (0, 0))
        self.client.post(reverse("recuperar", args=["cliente", self.cliente.pk]))
        self.assertEqual(list(Expediente.objects.all()), [self.expediente])

    def test_cambiar_el_cliente_lleva_tambien_los_documentos_de_la_papelera(self):
        documento, _ = crear_documento(
            archivo=SimpleUploadedFile("carta.txt", b"Hola"), cliente=self.cliente, expediente=self.expediente, usuario=self.admin,
        )
        papelera.eliminar(documento)
        otro = Cliente.objects.create(despacho=self.despacho, nombre="Otra persona")
        self.client.post(reverse("expediente_editar", args=[self.expediente.pk]), {
            "titulo": "Reclamación", "cliente": otro.pk, "jurisdiccion": "civil", "estado": "abierto",
            "responsable": self.admin.pk, "fecha_apertura": "2026-12-01",
        })
        documento.refresh_from_db()
        self.assertEqual(documento.cliente, otro)

    def test_texto_malicioso_se_escapa(self):
        self.cliente.nombre = "<script>alert(1)</script>"
        self.cliente.save()
        self.assertNotContains(self.client.get(reverse("cliente", args=[self.cliente.pk])), "<script>alert")


class Demostracion(CasoCRM):
    def test_volver_a_publicar_no_cierra_sesiones(self):
        demo.crear_despacho("una-clave-larga")
        self.assertTrue(self.client.login(username="demo", password="una-clave-larga"))
        demo.crear_despacho("una-clave-larga")
        self.assertEqual(self.client.get("/").status_code, 200)
        demo.crear_despacho("otra-clave-larga")
        self.assertEqual(self.client.get("/").status_code, 302)
